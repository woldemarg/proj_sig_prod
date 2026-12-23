"""`description.refresh_communities` (06 §7.3, §7.6; plan WP7.4, decision 14). On a corpus whose concept passports the
real concept refresh wrote: a run of the real analytics handler, joined with the concept passports in either order and
never before them; then runs planted as analytics writes them, so that each lineage event meets a planted summary.
Every community of a run gets the passport its members' stored parts sum to, and each level's `term_totals` and
`level_stats` are the sums over the run's communities; a member without stored parts is left out and counted; a job
before its precondition fails as retryable and succeeds later; a community that a run without its own job retired keeps
no summary and no passport; after a run that replaces every community (as after a `regrow`), the old ones leave the
level; a job whose run a later run has already ended in part writes only what is still active, and one whose run
it ended whole, like a pruned run, completes without work; a retry after a crash skips the level already on its
basis; a `repassport` writes every passport again under its profile and leaves the summaries (09 §8)."""

import contextlib
import itertools
import uuid
from collections import Counter, defaultdict
from typing import Any

import numpy as np
import pytest
from descriptiontest import CONFIG, DEMO, described, detected, grown, key, planted, states, summary
from graphtest import (
    ADAPTIVE,
    MEAN,
    REQUEUE,
    SCRIPT_MEANS,
    latin,
    read_on,
    rebind,
    schedule,
    started,
    switched,
)
from ig_coordinator.rules import RUN
from ig_description import communities, concepts, passport
from pgtest import connect, needs_database, rows
from pipelinetest import Crash, enqueue, envelope, logged_events, once, publish, reclaim
from psycopg.types.json import Jsonb

pytestmark = needs_database
JOBS = "SELECT job_id::text, status, result, scope->>'id' FROM pipeline.jobs WHERE job_type = %s ORDER BY enqueue_seq"
PROFILE = "analytics:planted@000000000000"
MEMBERS = """
SELECT m.concept_id, m.community_id, c.status, rc.parent_id, p.status FROM analytics.community_members m
JOIN analytics.run_communities rc ON (rc.run_id, rc.community_id) = (m.run_id, m.community_id)
JOIN analytics.communities c ON c.community_id = m.community_id
JOIN analytics.communities p ON p.community_id = rc.parent_id
WHERE m.run_id = %s ORDER BY 1
"""  # in the handler's order, so that the sums agree to the last bit
STORED = """
SELECT node_ref, member_count, members_sketch, top_entities, entity_profile, medoid_chunks, top_terms, basis, updated_at
FROM description.passports WHERE node_ref LIKE 'community:%%' ORDER BY node_ref
"""


CUT = """
SELECT node_ref FROM description.passports WHERE node_ref LIKE 'concept:%%' AND (entity_profile->>'capped')::boolean
"""
NAMED = """
SELECT e.entity_id, e.canonical_form, e.label, n.mention_degree FROM entity.entities e
JOIN graph.entity_nodes n USING (entity_id)
"""
HELD = """
SELECT 'community:' || g.community, e.label, count(DISTINCT x.entity_id), count(*)
FROM analytics_api.community_members_v1 m
JOIN analytics_api.communities_v1 c ON (c.run_id, c.community_id) = (m.run_id, m.community_id)
CROSS JOIN LATERAL (VALUES (m.community_id), (c.parent_id)) AS g (community)
JOIN graph_api.chunk_concepts_v1 a ON a.concept_id = m.concept_id
JOIN graph_api.chunk_entities_v1 x ON x.chunk_id = a.chunk_id AND x.link_type = 'mention'
JOIN entity_api.entities_v1 e ON e.entity_id = x.entity_id
WHERE m.run_id = %s GROUP BY 1, 2
"""  # from the read contracts: each community's distinct entities and its members' chunk mentions, by type


def jobs(url: str) -> list[tuple[Any, ...]]:
    return rows(url, JOBS, communities.JOB)


def run_of(
    url: str,
    epoch: int,
    level1: dict[str, list[int]],
    level2: dict[str, list[str]],
    names: dict[str, int],
    lineage: list[tuple[int, str, list[str], list[str]]],
    ended: dict[str, str] | None = None,
) -> tuple[str, dict[str, int]]:
    """A succeeded run on `epoch` planted as analytics writes one, its completion published and a scheduler pass:
    `level1` names its level-1 communities with their concepts and `level2` its level-2 ones with their level-1
    children; a name in `names` keeps that community, any other is minted. `lineage` and `ended` name communities. The
    run's id, and every name's community."""
    run_id, names = str(uuid.uuid4()), dict(names)
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status,"
            " finished_at) VALUES (%s, gen_random_uuid(), 'c', %s, %s, 'succeeded', now())",
            (run_id, PROFILE, epoch),
        )
        for level, groups in ((1, level1), (2, level2)):
            for name in [n for n in groups if n not in names]:
                [(names[name],)] = admin.execute(
                    "INSERT INTO analytics.communities (corpus_id, level, status, born_run, last_run)"
                    " VALUES ('c', %s, 'active', %s, %s) RETURNING community_id",
                    (level, run_id, run_id),
                ).fetchall()
        parent = {child: name for name, children in level2.items() for child in children}
        for name, held in level1.items():
            row = (run_id, names[name], 1, names[parent[name]], len(held))
            admin.execute("INSERT INTO analytics.run_communities VALUES (%s, %s, %s, %s, %s, 0)", row)
            for concept in held:
                admin.execute("INSERT INTO analytics.community_members VALUES (%s, %s, %s)", (run_id, concept, row[1]))
        for name, children in level2.items():
            size = sum(len(level1[child]) for child in children)
            admin.execute(
                "INSERT INTO analytics.run_communities VALUES (%s, %s, 2, NULL, %s, 0)", (run_id, names[name], size)
            )
        for ordinal, (level, event, before, after) in enumerate(lineage):
            ends = ([names[n] for n in before], [names[n] for n in after])
            admin.execute(
                "INSERT INTO analytics.lineage VALUES (%s, %s, %s, %s, %s, %s, NULL)",
                (run_id, ordinal, level, event, *ends),
            )
        for name, status in (ended or {}).items():
            admin.execute("UPDATE analytics.communities SET status = %s WHERE community_id = %s", (status, names[name]))
    payload = {"run_id": run_id, "based_on_epoch": epoch, "levels": 2, "lineage": {}, "analytics_profile": PROFILE}
    payload |= {"communities_by_level": {"1": len(level1), "2": len(level2)}}
    publish(url, envelope(RUN, f"run:{run_id}", payload))
    schedule(url)
    return run_id, names


def born(level1: dict[str, list[int]], level2: dict[str, list[str]]) -> list[tuple[int, str, list[str], list[str]]]:
    """A first run's lineage: every community a birth."""
    return [(1, "birth", [], [n]) for n in level1] + [(2, "birth", [], [n]) for n in level2]


def concepts_with_passports(url: str) -> list[int]:
    query = "SELECT node_ref FROM description.passports WHERE node_ref LIKE 'concept:%%'"
    return sorted(key(node) for (node,) in rows(url, query))


def expected(
    url: str, run_id: str, config: dict[str, Any] = CONFIG, centred: bool = False
) -> dict[str, dict[str, Any]]:
    """Each passport of the run's active communities by 06 §3 and §7.3 under the passport profile `config`, from whole
    tables read as the administrator: sums of the member concepts' stored parts, top terms under each level's totals
    over these communities; `centred`, the representative chunks among the rows as the growth read them, on its run's
    Latin mean (the texts are Latin)."""
    terms_of, size = config["terms"], config["sketch"]["size"]
    medoids_of = config["medoids"]
    chosen_by = (medoids_of["candidates"], medoids_of["count"], medoids_of["diversity"])
    [(epoch,)] = rows(url, "SELECT based_on_epoch FROM analytics.runs WHERE run_id = %s", run_id)
    groups: dict[tuple[int, int], list[int]] = defaultdict(list)
    for concept, first, first_status, second, second_status in rows(url, MEMBERS, run_id):
        if first_status == "active":
            groups[(1, first)].append(concept)
        if second_status == "active":
            groups[(2, second)].append(concept)
    stored = {
        key(node): (count, entities, medoids)
        for node, count, entities, medoids in rows(
            url,
            "SELECT node_ref, member_count, top_entities, medoid_chunks FROM description.passports"
            " WHERE node_ref LIKE 'concept:%%'",
        )
    }
    cut = {key(node) for (node,) in rows(url, CUT)}
    entities_of: dict[int, dict[int, int]] = defaultdict(dict)
    for node, entity, chunks in rows(url, "SELECT node_ref, entity_id, chunks FROM description.node_entities"):
        entities_of[key(node)][entity] = chunks
    named = {e: named for e, *named in rows(url, NAMED)}
    terms: dict[int, Counter[str]] = defaultdict(Counter)
    for node, term, tf in rows(
        url, "SELECT node_ref, term, tf FROM description.node_terms WHERE node_ref LIKE 'concept:%%'"
    ):
        terms[key(node)][term] = tf
    centroids = dict(rows(url, "SELECT concept_id, centroid::real[] FROM graph_api.concepts_v1"))
    vectors = dict(rows(url, "SELECT chunk_id, vector::real[] FROM ingestion.chunk_vectors"))
    vectors = {chunk: latin(vector, read_on(url)) for chunk, vector in vectors.items()} if centred else vectors
    forms = {
        e: (form, s)
        for e, form, s in rows(
            url,
            "SELECT e.entity_id, e.canonical_form, coalesce(n.specificity, 0) FROM entity.entities e"
            " LEFT JOIN graph_api.entity_nodes_v1 n USING (entity_id)",
        )
    }
    parts, totals = {}, {1: Counter[str](), 2: Counter[str]()}
    for (level, community), held in sorted(groups.items()):
        own = [c for c in held if c in stored]
        counts = passport.kept(sum((terms[c] for c in own), Counter[str]()), terms_of["kept_per_node"])
        totals[level].update(counts)
        frequency = Counter[int]()
        for c in own:
            frequency.update({e["entity_id"]: e["chunks"] for e in stored[c][1]})
        summed = sum((Counter(entities_of[c]) for c in own), Counter[int]())
        weighted = [(stored[c][0], centroids[c]) for c in own if c in centroids]
        ids = [m["chunk_id"] for c in own for m in stored[c][2]]
        medoids: list[dict[str, Any]] = []
        if weighted and ids:
            weights = np.array([w for w, _ in weighted], dtype=np.float64)
            centroid = weights @ np.array([v for _, v in weighted], dtype=np.float64) / weights.sum()
            matrix = np.array([vectors[i] for i in ids], dtype=np.float64)
            medoids = passport.medoids(ids, matrix, centroid, *chosen_by)
        parts[f"community:{community}"] = {
            "level": level,
            "terms": counts,
            "entities": passport.top_entities(
                [(e, forms[e][0], n, forms[e][1]) for e, n in frequency.items()], config["entities"]["count"]
            ),
            "profile": passport.entity_profile(
                ((e, named[e][0], named[e][1], n, named[e][2]) for e, n in summed.items()),
                sum(stored[c][0] for c in own),
                config["entities"]["per_label"],
                len(own) < len(held) or bool(cut & set(own)),
            ),
            "medoids": medoids,
            "member_count": len(held),
            "sketch": passport.sketch(held, size),
            "basis": {"epoch": epoch, "run_id": run_id},
        }
    for part in parts.values():
        level = part.pop("level")
        nodes = sum(1 for (lv, _) in groups if lv == level)
        part["top"] = passport.top_terms(
            part["terms"], totals[level], sum(totals[level].values()) / nodes, terms_of["count"]
        )
    return parts


def found(url: str) -> dict[str, dict[str, Any]]:
    """Each stored community passport's parts, as `expected` gives them."""
    terms: dict[str, dict[str, int]] = defaultdict(dict)
    for node, term, tf in rows(
        url, "SELECT node_ref, term, tf FROM description.node_terms WHERE node_ref LIKE 'community:%%'"
    ):
        terms[node][term] = tf
    return {
        node: {
            "terms": terms[node],
            "entities": entities,
            "profile": profile,
            "medoids": medoids,
            "member_count": count,
            "sketch": sketch,
            "basis": basis,
            "top": top,
        }
        for node, count, sketch, entities, profile, medoids, top, basis, _ in rows(url, STORED)
    }


def counted(url: str, run_id: str) -> None:
    """Each community level's `term_totals` and `level_stats` are the sums over the run's active communities, and no
    community outside them keeps term counts (06 §7.3)."""
    refs = {
        level: [
            f"community:{c}"
            for (c,) in rows(
                url,
                "SELECT rc.community_id FROM analytics.run_communities rc JOIN analytics.communities c"
                " USING (community_id) WHERE rc.run_id = %s AND rc.level = %s AND c.status = 'active'",
                run_id,
                level,
            )
        ]
        for level in (1, 2)
    }
    summed = (
        "SELECT term, sum(tf)::bigint FROM description.node_terms WHERE node_ref = ANY(%s) GROUP BY term ORDER BY 1"
    )
    for level, nodes in refs.items():
        assert rows(url, "SELECT term, f FROM description.term_totals WHERE level = %s ORDER BY 1", level) == rows(
            url, summed, nodes
        )
        [(total,)] = rows(
            url, "SELECT coalesce(sum(tf), 0)::bigint FROM description.node_terms WHERE node_ref = ANY(%s)", nodes
        )
        assert rows(url, "SELECT nodes, terms_total FROM description.level_stats WHERE level = %s", level) == [
            (len(nodes), total)
        ]
    held = {
        node
        for (node,) in rows(
            url, "SELECT DISTINCT node_ref FROM description.node_terms WHERE node_ref LIKE 'community:%%'"
        )
    }
    assert held <= set(refs[1] + refs[2])


@pytest.mark.parametrize(
    ("run_first", "centred"),
    [(True, False), (False, False), (True, True)],
    ids=["run-first", "passports-first", "centred"],
)
def test_the_join_waits_for_the_concept_passports_and_every_community_gets_its_passport(
    url: str, growth: str, run_first: bool, centred: bool
) -> None:
    if centred:  # the representative chunks are then the nearest the centroids among the rows the growth read
        rebind(url, growth, "centred", script_means=SCRIPT_MEANS)
    ids = grown(url, 4, analytics=dict(DEMO["config"]))
    with connect(url) as admin:  # a second type: the stub extractor knows one
        admin.execute("UPDATE entity.entities SET label = 'place' WHERE entity_id %% 2 = 0", ())
    for step in (detected, described) if run_first else (described, detected):
        assert not jobs(url)  # never before both: the run, and the concept passports at its epoch
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    [(_, status, _, scope)] = jobs(url)
    assert (status, scope) == ("queued", run_id)
    assert described(url, communities.JOB)
    parts = expected(url, run_id, centred=centred)
    other = expected(url, run_id, centred=not centred)
    assert [p["medoids"] for p in parts.values()] != [p["medoids"] for p in other.values()], "premise: spaces differ"
    assert found(url) == parts and len(parts) > 2
    assert {(node, label): tuple(counts) for node, label, *counts in rows(url, HELD, run_id)} == {
        (node, of["label"]): (of["entities"], of["chunks"])
        for node, p in parts.items()
        for of in p["profile"]["labels"]
    }
    assert not any(part["profile"]["capped"] for part in parts.values())
    assert any(len(part["profile"]["labels"]) > 1 for part in parts.values()), "premise: a community of two types"
    counted(url, run_id)
    [(_, status, result, _)] = jobs(url)
    assert status == "succeeded" and result == {
        "scope": "communities",
        "basis": {"epoch": 1, "run_id": run_id},
        "nodes_updated": len(parts),
        "summaries_staled": 0,
        "passport_profile": ids["passport"],
        "members_without_parts": 0,
    }
    assert [e["payload"] for e in logged_events(url) if e["payload"].get("scope") == "communities"] == [result]
    assert rows(url, "SELECT stream, run_id::text FROM description.applied WHERE stream = 'communities'") == [
        ("communities", run_id)
    ]


@pytest.mark.parametrize("switch", [False, True])
def test_under_adaptive_centring_a_level_reads_its_run_s_frame_and_none_after_a_regrow_s_switch(
    url: str, growth: str, switch: bool
) -> None:
    """The representative chunks are read on the run's own means; after a regrow's switch the basis epoch's run has no
    frame, so no level is written and the run of the switch's epoch writes them (04 §3.3, step 3c; §7.7)."""
    rebind(url, growth, "adaptive", **ADAPTIVE)
    grown(url, 4, analytics=dict(DEMO["config"]))
    for step in (described, detected):
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    assert not np.allclose(read_on(url), MEAN), "premise: the run's means are not its profile's"
    if switch:
        switched(url)
    assert described(url, communities.JOB)
    assert found(url) == ({} if switch else expected(url, run_id, centred=True))
    assert [status for _, status, _, _ in jobs(url)] == ["succeeded"]


def test_a_community_keeps_only_its_profile_s_highest_summed_counts(url: str, growth: str) -> None:
    small = CONFIG | {"terms": CONFIG["terms"] | {"kept_per_node": 5}}
    grown(url, 4, analytics=dict(DEMO["config"]), passport=small)
    for step in (described, detected):
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    assert described(url, communities.JOB)
    assert any(len(part["terms"]) > 5 for part in expected(url, run_id).values())  # the cut matters
    assert found(url) == expected(url, run_id, small)
    counted(url, run_id)


@pytest.mark.parametrize("keys", [{"kept_per_node": 1}, None], ids=["cut", "no-cap"])
def test_a_community_s_entity_profile_is_a_lower_bound_over_cut_members_and_null_without_the_cap(
    url: str, growth: str, keys: dict[str, int] | None
) -> None:
    entities = {"count": 5} if keys is None else CONFIG["entities"] | keys
    grown(url, 4, analytics=dict(DEMO["config"]), passport=CONFIG | {"entities": entities})
    for step in (described, detected):
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    assert described(url, communities.JOB)
    profiles = [part["profile"] for part in found(url).values()]
    if keys is None:
        assert profiles and not any(profiles)
        return
    assert found(url) == expected(url, run_id, CONFIG | {"entities": entities})
    held = Counter(node for node, _, n, _ in rows(url, HELD, run_id) for _ in range(n))
    assert all(p["capped"] and p["entities"] < held[node] for node, p in zip(found(url), profiles, strict=True))


def test_a_member_without_an_entity_profile_makes_its_communities_lower_bounds(url: str, growth: str) -> None:
    """A concept whose passport another passport profile wrote, or a release before the profile's: it stores none of its
    entities, so a community that holds it cannot be exact (06 §7.3)."""
    grown(url, 4, analytics=dict(DEMO["config"]))
    for step in (described, detected):
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    [(bare, *_), *_] = members = rows(url, MEMBERS, run_id)
    with connect(url) as admin:
        admin.execute("DELETE FROM description.node_entities WHERE node_ref = %s", (f"concept:{bare}",))
        admin.execute(
            "UPDATE description.passports SET entity_profile = NULL WHERE node_ref = %s", (f"concept:{bare}",)
        )
    assert described(url, communities.JOB)
    held = {f"community:{c}" for concept, first, _, second, _ in members if concept == bare for c in (first, second)}
    assert {node for node, part in found(url).items() if part["profile"]["capped"]} == held < found(url).keys()


def test_a_concept_refresh_that_commits_during_a_level_s_reads_is_not_seen_in_part(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As a second worker's of a later epoch: a profile that says it is exact would miss the removed member's."""
    grown(url, 4, analytics=dict(DEMO["config"]))
    for step in (described, detected):
        assert step(url)
        schedule(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    [(gone, first, *_), *_] = rows(url, MEMBERS, run_id)
    before, framed = expected(url, run_id)[f"community:{first}"], concepts.frame

    def meanwhile(*args: Any) -> Any:
        with connect(url) as admin:
            for table in ("passports", "node_terms", "node_entities"):
                admin.execute(f"DELETE FROM description.{table} WHERE node_ref = %s", (f"concept:{gone}",))
        return framed(*args)

    monkeypatch.setattr(concepts, "frame", meanwhile)
    assert described(url, communities.JOB)
    after = found(url)[f"community:{first}"]
    assert after["profile"] == before["profile"] and after["terms"] == before["terms"]


def levels(url: str, run_id: str) -> dict[tuple[int, frozenset[int]], int]:
    """Each community of a run by its level and its member concepts."""
    held: dict[tuple[int, int], list[int]] = defaultdict(list)
    for concept, first, _, second, _ in rows(url, MEMBERS, run_id):
        held[1, first].append(concept)
        held[2, second].append(concept)
    return {(level, frozenset(members)): community for (level, community), members in held.items()}


def related(*groups: list[int]) -> list[tuple[str, Any]]:
    """The concepts' related pairs replaced by every pair within each group, each of cosine 0.9."""
    pairs = [pair for group in groups for pair in itertools.combinations(sorted(group), 2)]
    insert = (
        "INSERT INTO graph.concept_related SELECT lo, hi, 0.9 FROM unnest(%s::bigint[], %s::bigint[]) AS x (lo, hi)"
    )
    return [("DELETE FROM graph.concept_related", None), (insert, [list(x) for x in zip(*pairs, strict=True)])]


def test_a_planted_merge_and_a_planted_split_make_the_lineage_and_the_summaries_06_names(url: str, growth: str) -> None:
    """06 §10 criterion 5 through the real jobs under the demo profile. Texts without names leave the supergraph its
    planted related pairs alone: three pairs and a clique of six, then, after the next epoch, one clique of the six
    concepts of the pairs and three pairs of the six. Each predecessor and successor share a third of their union
    (below `theta`), and the smaller lies within the larger (`containment`), at both levels. A continued community whose
    summary was made over a member it never had turns stale."""
    grown(url, 4, named=False, analytics=dict(DEMO["config"]))
    assert described(url)
    c = concepts_with_passports(url)
    pairs, six = [c[0:2], c[2:4], c[4:6]], [c[6:8], c[8:10], c[10:12]]
    with connect(url) as admin:
        for statement, params in related(*pairs, c[6:12]):
            admin.execute(statement, params)
    assert detected(url)
    schedule(url)
    assert described(url, communities.JOB)
    [(first,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    before = levels(url, first)
    assert sorted(len(held) for _, held in before) == [1] * 2 * (len(c) - 12) + [2] * 6 + [6] * 2
    shifted = before[1, frozenset(c[12:13])]  # its summary over one member more: a shift of 0.5, beyond 0.2
    for (_, held), community in before.items():
        summary(url, f"community:{community}", sorted(held) + ([c[13]] if community == shifted else []))
    planted(url, {}, *related(c[0:6], *six))
    assert described(url) and detected(url)
    schedule(url)
    assert described(url, communities.JOB)
    [(second,)] = rows(
        url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded' AND run_id <> %s", first
    )
    after = levels(url, second)
    events = rows(url, "SELECT level, event, from_ids, to_ids FROM analytics.lineage WHERE run_id = %s", second)
    assert Counter(event for _, event, _, _ in events) == {"continuation": 2 * (len(c) - 12), "merge": 2, "split": 2}
    for level in (1, 2):
        merged = sorted(before[level, frozenset(p)] for p in pairs), [after[level, frozenset(c[0:6])]]
        split = [before[level, frozenset(c[6:12])]], sorted(after[level, frozenset(p)] for p in six)
        assert [(sorted(f), t) for lv, e, f, t in events if (lv, e) == (level, "merge")] == [merged]
        assert [(f, sorted(t)) for lv, e, f, t in events if (lv, e) == (level, "split")] == [split]
    ended = {before[level, frozenset(g)] for level in (1, 2) for g in [*pairs, c[6:12]]}
    state = {i: "closed" if i in ended else "stale" if i == shifted else "fresh" for i in before.values()}
    assert states(url) == {f"community:{i}": s for i, s in state.items()}
    [*_, (_, _, result, _)] = jobs(url)
    assert result["summaries_staled"] == 1
    assert found(url) == expected(url, second)
    counted(url, second)


def enqueued(url: str, run_id: str, profile_id: str) -> None:
    """The run's community job enqueued as an operator's retry could, whatever the join holds."""
    job = {
        "job_type": communities.JOB,
        "corpus_id": "c",
        "scope": {"kind": "run", "id": run_id},
        "profile_id": profile_id,
        "ordering_key": f"{communities.JOB}|c",
        "sequence": 1,
        "input": {"run_id": run_id, "based_on_epoch": 1},
        "correlation_id": str(uuid.uuid4()),
        "causation_id": str(uuid.uuid4()),
    }
    with connect(url, "coordinator") as conn:
        enqueue(conn, job)


def test_a_job_before_its_precondition_fails_as_retryable_and_succeeds_later(url: str, growth: str) -> None:
    ids = grown(url, 3, analytics=dict(DEMO["config"]))
    assert detected(url)
    [(run_id,)] = rows(url, "SELECT run_id::text FROM analytics.runs WHERE status = 'succeeded'")
    enqueued(url, run_id, ids["passport"])  # before the join
    assert described(url, communities.JOB)
    [(job_id, status, _, _)] = jobs(url)
    [(error,)] = rows(url, "SELECT error FROM pipeline.jobs WHERE job_id = %s", job_id)
    assert status == "queued" and (error["code"], error["retryable"]) == ("conflict", True) and not found(url)
    assert described(url)  # the concept passports reach the run's epoch
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    assert described(url, communities.JOB)
    assert [status for _, status, _, _ in jobs(url)] == ["succeeded"] and found(url) == expected(url, run_id)


def test_a_job_for_a_run_that_has_not_completed_is_not_found(url: str, growth: str) -> None:
    ids = grown(url)
    assert described(url)
    run_id = str(uuid.uuid4())
    with connect(url) as admin:
        admin.execute(
            "INSERT INTO analytics.runs (run_id, job_id, corpus_id, analytics_profile, based_on_epoch, status)"
            " VALUES (%s, gen_random_uuid(), 'c', %s, 1, 'running')",
            (run_id, PROFILE),
        )
    enqueued(url, run_id, ids["passport"])
    assert described(url, communities.JOB)
    [(job_id, status, _, _)] = jobs(url)
    [(error,)] = rows(url, "SELECT error FROM pipeline.jobs WHERE job_id = %s", job_id)
    assert (status, error["code"], error["retryable"]) == ("dead", "not_found", False) and found(url) == {}


def test_each_lineage_event_does_to_the_summaries_what_06_says(url: str, growth: str) -> None:
    grown(url, 4)
    assert described(url)
    c = concepts_with_passports(url)
    assert len(c) >= 18
    lost = c[15]  # a member without stored parts: dormant through the runs' epoch (06 §7.3)
    planted(
        url,
        {f"concept:{lost}": "status_changed"},
        ("UPDATE graph.concepts SET status = 'dormant' WHERE concept_id = %s", (lost,)),
    )
    assert described(url)
    one = {"A": [c[0], c[1], lost], "B": [c[2], c[3]], "C": [c[4]], "D": [c[5]], "E": [c[6], c[7]], "F": [c[8]]}
    one |= {"G": [c[9], c[10]], "H": [c[11]], "K": [c[16]]}
    tops = {"P": ["A", "B", "C", "D"], "Q": ["E", "F", "G", "H", "K"]}
    first, names = run_of(url, 2, one, tops, {}, born(one, tops))
    assert described(url, communities.JOB)
    concepts_of = {**one, **{n: [x for child in children for x in one[child]] for n, children in tops.items()}}
    for name, held in concepts_of.items():
        summary(url, f"community:{names[name]}", held)
    two = {"A": [c[0], c[1], lost], "B": [c[2]], "M": [c[3], c[4], c[5]], "E1": [c[6]], "E2": [c[7]]}
    two |= {"G": [c[9], c[10], c[12]], "H": [c[11], c[13]], "N": [c[14]], "K": [c[16], c[17]]}
    lineage = [
        (1, "continuation", ["A"], ["A"]),  # the same members: stays fresh (06 §10 criterion 4)
        (1, "contraction", ["B"], ["B"]),
        (1, "merge", ["C", "D"], ["M"]),
        (1, "split", ["E"], ["E1", "E2"]),
        (1, "death", ["F"], []),
        (1, "continuation", ["G"], ["G"]),  # a third of its members new: beyond 0.2
        (1, "expansion", ["H"], ["H"]),
        (1, "expansion", ["K"], ["K"]),  # its summary already made from this run's passport: kept (06 §7.6)
        (1, "birth", [], ["N"]),
        (2, "continuation", ["P"], ["P"]),  # its concepts unchanged
        (2, "continuation", ["Q"], ["Q"]),
    ]
    ended = {"C": "merged", "D": "merged", "E": "split", "F": "retired"}
    epoch = planted(url, {})  # a run per epoch: the epoch is the join's sequence
    assert described(url)
    tops = {"P": ["A", "B", "M"], "Q": ["E1", "E2", "G", "H", "N", "K"]}
    second, names = run_of(url, epoch, two, tops, names, lineage, ended)
    with connect(url) as admin:
        admin.execute(
            "UPDATE description.summaries SET basis = jsonb_build_object('epoch', %s::bigint, 'run_id', %s::text)"
            " WHERE node_ref = %s",
            (epoch, second, f"community:{names['K']}"),
        )
    assert described(url, communities.JOB)
    by_name = {f"community:{i}": n for n, i in names.items()}
    assert {by_name[node]: state for node, state in states(url).items()} == {
        "A": "fresh",
        "B": "stale",
        "C": "closed",
        "D": "closed",
        "E": "closed",
        "F": "closed",
        "G": "stale",
        "H": "stale",
        "K": "fresh",
        "P": "fresh",
        "Q": "stale",
    }
    parts = expected(url, second)
    assert found(url) == parts and {by_name[node] for node in parts} == {*two, "P", "Q"}
    counted(url, second)
    [*_, (_, _, result, _)] = jobs(url)
    assert (result["nodes_updated"], result["summaries_staled"], result["members_without_parts"]) == (15, 4, 2)


def test_a_community_that_a_run_without_its_own_job_retired_keeps_no_summary_and_no_passport(
    url: str, growth: str
) -> None:
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2]], "F": [c[3]]}, {"P": ["A", "B", "F"]}
    _, names = run_of(url, 1, one, tops, {}, born(one, tops))
    assert described(url, communities.JOB)
    for name in ("A", "F"):
        summary(url, f"community:{names[name]}", one[name])
    second, third = planted(url, {}), planted(url, {})  # their concept refresh queued, coalesced, not run
    lineage = [(1, "continuation", ["A"], ["A"]), (1, "continuation", ["B"], ["B"]), (1, "death", ["F"], [])]
    two = {"A": one["A"], "B": one["B"]}
    run_of(url, second, two, {"P": ["A", "B"]}, names, [*lineage, (2, "continuation", ["P"], ["P"])], {"F": "retired"})
    same = [(1, "continuation", [n], [n]) for n in two] + [(2, "continuation", ["P"], ["P"])]
    last, _ = run_of(url, third, two, {"P": ["A", "B"]}, names, same)
    assert len(jobs(url)) == 1  # both runs wait for the concept passports
    assert described(url)
    schedule(url)
    assert [scope for *_, scope in jobs(url)][1:] == [last]  # the newest run only
    assert described(url, communities.JOB)
    assert states(url) == {f"community:{names['A']}": "fresh", f"community:{names['F']}": "closed"}
    assert found(url) == expected(url, last) and f"community:{names['F']}" not in found(url)
    counted(url, last)


@pytest.mark.parametrize("all_ended", [False, True], ids=["part-ended", "all-ended"])
def test_a_job_whose_run_a_later_run_already_ended_writes_only_what_is_still_active(
    url: str, growth: str, all_ended: bool
) -> None:
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "F": [c[2]]}, {"P": ["A", "F"]}
    first, names = run_of(url, 1, one, tops, {}, born(one, tops))
    epoch = planted(url, {})
    assert described(url)
    if all_ended:  # as after a `regrow`
        two, again = {"X": [c[0], c[1], c[2]]}, {"R": ["X"]}
        lineage = [(1, "death", ["A"], []), (1, "death", ["F"], []), (2, "death", ["P"], []), *born(two, again)]
        ended = {n: "retired" for n in ("A", "F", "P")}
    else:
        two, again = {"A": one["A"]}, {"P": ["A"]}
        lineage = [(1, "continuation", ["A"], ["A"]), (1, "death", ["F"], []), (2, "contraction", ["P"], ["P"])]
        ended = {"F": "retired"}
    second, _ = run_of(url, epoch, two, again, names, lineage, ended)
    assert [scope for *_, scope in jobs(url)] == [first, second]  # both queued before either runs
    assert described(url, communities.JOB)
    [(_, status, result, _), _] = jobs(url)
    assert status == "succeeded" and found(url) == expected(url, first) and (result is None) == all_ended
    if not all_ended:
        counted(url, first)
    assert described(url, communities.JOB)
    assert found(url) == expected(url, second)
    counted(url, second)


def test_after_a_run_that_replaces_every_community_each_level_counts_the_new_run_only(url: str, growth: str) -> None:
    """As after a `regrow`: every community of the run is a birth and every earlier one a death."""
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2], c[3]]}, {"P": ["A", "B"]}
    _, names = run_of(url, 1, one, tops, {}, born(one, tops))
    assert described(url, communities.JOB)
    two, again = {"X": [c[0], c[1], c[2]], "Y": [c[3]]}, {"R": ["X", "Y"]}
    deaths = [(1, "death", ["A"], []), (1, "death", ["B"], []), (2, "death", ["P"], [])]
    epoch = planted(url, {})
    assert described(url)
    ended = {n: "retired" for n in ("A", "B", "P")}
    second, _ = run_of(url, epoch, two, again, names, deaths + born(two, again), ended)
    assert described(url, communities.JOB)
    assert found(url) == expected(url, second) and len(found(url)) == 3
    counted(url, second)


def test_a_crash_after_a_level_then_the_retry_skips_the_level_on_its_basis(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2], c[3]]}, {"P": ["A", "B"]}
    run_id, names = run_of(url, 1, one, tops, {}, born(one, tops))
    crashed = once(monkeypatch, communities, "levelled")
    with contextlib.suppress(Crash):
        described(url, communities.JOB)
    assert crashed.is_set()
    before = {node: stamp for node, *_, stamp in rows(url, STORED)}  # level 1 committed
    assert set(before) == {f"community:{names['A']}", f"community:{names['B']}"}
    [(job_id, *_)] = jobs(url)
    with connect(url) as admin:
        reclaim(admin, job_id)
        admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (job_id,))
    assert described(url, communities.JOB)
    assert found(url) == expected(url, run_id)
    assert {node: stamp for node, *_, stamp in rows(url, STORED) if node in before} == before
    [(_, status, result, _)] = jobs(url)
    assert status == "succeeded" and result["nodes_updated"] == 1  # level 2 only (06 §7.6)
    counted(url, run_id)


def test_a_repassport_writes_every_passport_under_its_profile_and_leaves_the_summaries(url: str, growth: str) -> None:
    old = CONFIG | {"entities": {"count": CONFIG["entities"]["count"]}}  # as registered before the entity profile
    grown(url, passport=old)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": c[2:]}, {"P": ["A", "B"]}
    lineage = [(1, "expansion", ["A"], ["A"]), (1, "continuation", ["B"], ["B"]), (2, "birth", [], ["P"])]
    run_id, names = run_of(url, 1, one, tops, {}, lineage)
    assert described(url, communities.JOB)
    [(members,)] = rows(url, "SELECT array_agg(chunk_id) FROM graph.chunk_concepts WHERE concept_id = %s", c[0])
    summary(url, f"concept:{c[0]}", members)
    summary(url, f"community:{names['A']}", one["A"])
    with connect(url) as admin:
        made = "UPDATE description.summaries SET basis = %s WHERE node_ref LIKE 'community:%%'"
        admin.execute(made, (Jsonb({"epoch": 1, "run_id": run_id}),))  # written after the run: its expansion shows
    summaries = rows(url, "SELECT to_jsonb(s) FROM description.summaries s ORDER BY node_ref")
    assert set(states(url).values()) == {"fresh"}
    parts = "SELECT node_ref, top_entities, medoid_chunks, member_count, members_sketch, basis"
    parts += " FROM description.passports ORDER BY 1"  # the concepts' top terms are ranked again (06 §7.2)
    before, profiles = rows(url, parts), "SELECT passport_profile, entity_profile IS NULL, count(*) {} GROUP BY 1, 2"
    profiles = profiles.format("FROM description.passports")
    with connect(url, "coordinator") as conn:
        register = "SELECT pipeline.register_profile('passport', 'new', %s)"
        [(to,)] = conn.execute(register, (Jsonb(CONFIG),)).fetchall()
    [(was, *_)] = rows(url, profiles)
    campaign = started(url, "repassport", to)
    assert described(url)
    schedule(url)
    assert rows(url, profiles + " ORDER BY 2") == [(to, False, len(c)), (was, True, 3)]  # the concepts first
    assert described(url, communities.JOB)
    schedule(url)
    assert rows(url, "SELECT status FROM pipeline.campaigns WHERE campaign_id = %s", campaign) == [("completed",)]
    assert rows(url, "SELECT profile_id FROM pipeline.corpus_profiles WHERE (corpus_id, kind) = ('c', 'passport')") == [
        (to,)
    ]
    assert rows(url, profiles) == [(to, False, len(before))] and rows(url, parts) == before
    assert found(url) == expected(url, run_id)
    assert rows(url, "SELECT to_jsonb(s) FROM description.summaries s ORDER BY node_ref") == summaries
    stamps, events = rows(url, "SELECT node_ref, updated_at FROM description.passports ORDER BY 1"), logged_events(url)
    with connect(url) as admin:  # both jobs delivered again
        for job_type in (concepts.JOB, communities.JOB):
            admin.execute(REQUEUE + " AND campaign_id IS NOT NULL", (job_type,))
    assert described(url) and described(url, communities.JOB)
    assert logged_events(url) == events
    started(url, "repassport", to)  # to the profile already bound: nothing to write
    for job_type in (concepts.JOB, communities.JOB):
        assert described(url, job_type)
        schedule(url)
    assert rows(url, "SELECT DISTINCT status FROM pipeline.campaigns") == [("completed",)]
    assert rows(url, "SELECT node_ref, updated_at FROM description.passports ORDER BY 1") == stamps


@pytest.mark.parametrize("campaign", [False, True])
def test_a_run_whose_rows_are_pruned_completes_without_work(url: str, growth: str, campaign: bool) -> None:
    """In a campaign with its event, which closes it: without one the campaign would hold its corpus for good."""
    ids = grown(url)
    assert described(url)
    run_id, _ = run_of(url, 1, {}, {}, {}, [])
    if campaign:
        with connect(url) as admin:
            given = "UPDATE pipeline.jobs SET campaign_id = gen_random_uuid() WHERE job_type = %s"
            admin.execute(given, (communities.JOB,))
    assert described(url, communities.JOB)
    if campaign:
        payload = {"scope": "communities", "basis": {"epoch": 1, "run_id": run_id}, "nodes_updated": 0}
        payload |= {"summaries_staled": 0, "passport_profile": ids["passport"], "members_without_parts": 0}
        assert [e["payload"] for e in logged_events(url) if e["payload"].get("scope") == "communities"] == [payload]
        assert not found(url)
        return
    [(_, status, result, _)] = jobs(url)
    assert (status, result, found(url)) == ("succeeded", None, {})
    assert not [e for e in logged_events(url) if e["payload"].get("scope") == "communities"]
    assert not rows(url, "SELECT FROM description.applied WHERE stream = 'communities'")


def test_a_current_run_without_communities_ends_every_earlier_one(url: str, growth: str) -> None:
    """As after every document is deleted: the current run has no community, and the job still closes the earlier
    ones and empties each level's counts."""
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]]}, {"P": ["A"]}
    _, names = run_of(url, 1, one, tops, {}, born(one, tops))
    assert described(url, communities.JOB)
    summary(url, f"community:{names['A']}", one["A"])
    epoch = planted(url, {})
    assert described(url)
    deaths = [(1, "death", ["A"], []), (2, "death", ["P"], [])]
    second, _ = run_of(url, epoch, {}, {}, names, deaths, {"A": "retired", "P": "retired"})
    with connect(url) as admin:  # as analytics switches it
        admin.execute("INSERT INTO analytics.current_run (corpus_id, run_id) VALUES ('c', %s)", (second,))
    assert described(url, communities.JOB)
    assert found(url) == {} and states(url) == {f"community:{names['A']}": "closed"}
    counted(url, second)
    [*_, (_, status, result, _)] = jobs(url)
    assert status == "succeeded" and result["nodes_updated"] == 2


def test_an_attempt_that_meets_a_newer_runs_passports_writes_nothing(url: str, growth: str) -> None:
    """As an attempt of an older run's job whose lease ran out, resumed after its retry and the newer run's job."""
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2]]}, {"P": ["A", "B"]}
    _, names = run_of(url, 1, one, tops, {}, born(one, tops))
    assert described(url, communities.JOB)
    epoch = planted(url, {})
    assert described(url)
    two, lineage = {"A": [c[0], c[1], c[2]]}, [(1, "expansion", ["A"], ["A"]), (1, "death", ["B"], [])]
    second, _ = run_of(
        url, epoch, two, {"P": ["A"]}, names, [*lineage, (2, "continuation", ["P"], ["P"])], {"B": "retired"}
    )
    assert described(url, communities.JOB)
    summary(url, f"community:{names['A']}", two["A"])
    before = rows(url, STORED)
    [(job_id, *_), _] = jobs(url)
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'queued', available_at = now() WHERE job_id = %s", (job_id,))
    assert described(url, communities.JOB)
    assert rows(url, STORED) == before and states(url) == {f"community:{names['A']}": "fresh"}
    counted(url, second)


def test_an_attempt_whose_retry_wrote_its_level_meanwhile_writes_nothing(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As an attempt that read its level's parts, then lost its lease before its write while its retry completed the
    job over a member's changed term counts: the level stays as the retry wrote it (06 §7.6)."""
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2]]}, {"P": ["A", "B"]}
    run_id, _ = run_of(url, 1, one, tops, {}, born(one, tops))
    original, retried = communities.locked, []

    def late(task: Any, epoch: int) -> None:
        if not retried:
            monkeypatch.setattr(communities, "locked", original)
            with connect(url) as admin:
                admin.execute("UPDATE description.node_terms SET tf = tf + 7 WHERE node_ref = %s", (f"concept:{c[0]}",))
                reclaim(admin, task.job["job_id"])
                admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (task.job["job_id"],))
            retried.append(described(url, communities.JOB))
        original(task, epoch)

    monkeypatch.setattr(communities, "locked", late)
    assert described(url, communities.JOB)
    assert retried == [True] and found(url) == expected(url, run_id)
    counted(url, run_id)


def test_an_attempt_that_meets_a_newer_run_without_communities_writes_nothing(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As an attempt that read its run's members, then lost its lease while its retry and the job of a newer run
    without communities completed: no passport shows the newer run, the communities stream's marker does."""
    grown(url)
    assert described(url)
    c = concepts_with_passports(url)
    one, tops = {"A": [c[0], c[1]], "B": [c[2]]}, {"P": ["A", "B"]}
    _, names = run_of(url, 1, one, tops, {}, born(one, tops))
    original, newer = communities.levelled, []

    def resumed(task: Any, *args: Any) -> tuple[int, int]:
        if not newer:
            monkeypatch.setattr(communities, "levelled", original)
            with connect(url) as admin:
                reclaim(admin, task.job["job_id"])
                admin.execute("UPDATE pipeline.jobs SET available_at = now() WHERE job_id = %s", (task.job["job_id"],))
            assert described(url, communities.JOB)  # the retry
            epoch = planted(url, {})
            assert described(url)
            deaths = [(1, "death", ["A"], []), (1, "death", ["B"], []), (2, "death", ["P"], [])]
            second, _ = run_of(url, epoch, {}, {}, names, deaths, {n: "retired" for n in ("A", "B", "P")})
            with connect(url) as admin:  # as analytics switches it
                admin.execute("INSERT INTO analytics.current_run (corpus_id, run_id) VALUES ('c', %s)", (second,))
            assert described(url, communities.JOB)
            newer.append(second)
        return original(task, *args)

    monkeypatch.setattr(communities, "levelled", resumed)
    assert described(url, communities.JOB)
    assert newer and found(url) == {}
    counted(url, newer[0])
    assert rows(url, "SELECT run_id::text FROM description.applied WHERE stream = 'communities'") == [(newer[0],)]
