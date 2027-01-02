"""`description.refresh_communities` (06 §7.3, §7.6; PL-58, PL-76): the passports of a run's communities, the run's
lineage applied to their summaries, and the communities that are no longer active closed.

The job's run is its scope. It needs the concept passports at or beyond the run's `based_on_epoch`, and fails as
retryable before; a run that is no longer current and has no active community left (pruned, or ended by a later run)
completes without work, in a `repassport` with the event that closes it (09 §8). Each level is written in one
transaction, under the lock of the corpus's term counts that the concept refresh takes, for the run's communities that
are still `active`: a community's term counts are the sums of its member concepts' stored counts, its entity profile is
counted from the sums of their stored entity counts, its entities and representative chunks are chosen among its
members' own, its sketch is over its member concepts, and the level's `term_totals` and `level_stats` are computed over
those communities, empty for a current run without any. A level whose communities are all on the run's basis under the
job's profile is skipped. A member concept without a passport is left out of the sums and counted. The centroids and the
means the growth read the vectors on are one frame of the basis epoch's growth run (`concepts.frame`); after a regrow's
switch that run has none, and no level is written. Then, in one transaction under the same lock, the lineage: a
continuation's `fresh` summary turns `stale` when its members shifted beyond its profile's `stale_shift`, and an
expansion's or a contraction's `fresh` summary turns `stale` unless it was made from this run's passport; and,
set-based, every community that is not `active` loses its passport and term counts, and its summary is closed, which is
also what the lineage's merges, splits and deaths ask; and a `fresh` description turns `stale` when a source of it is
not among its community's parts in the run (PL-140). A transaction that finds a newer run's community passports, or
the communities stream applied to a newer run, writes nothing: it belongs to an attempt whose lease ran out."""

from collections import Counter, defaultdict
from typing import Any

import numpy as np
import psycopg
from ig_common.centring import centred
from ig_common.worker import JobFailed, LeaseLost, Task
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

from ig_description import concepts, passport, summaries

JOB = "description.refresh_communities"
RUN = """
SELECT r.based_on_epoch, r.current, e.growth_run FROM analytics_api.runs_v1 r
JOIN graph_api.epochs_v1 e ON (e.corpus_id, e.epoch) = (r.corpus_id, r.based_on_epoch)
WHERE r.run_id = %s AND r.corpus_id = %s AND r.status IN ('succeeded', 'superseded')
"""
MEMBERS = """
SELECT m.concept_id, m.community_id, c.status = 'active', c.parent_id, p.status = 'active'
FROM analytics_api.community_members_v1 m
JOIN analytics_api.communities_v1 c ON (c.run_id, c.community_id) = (m.run_id, m.community_id)
JOIN analytics_api.communities_v1 p ON (p.run_id, p.community_id) = (m.run_id, c.parent_id)
WHERE m.run_id = %s ORDER BY 1
"""  # each member concept's community of level 1 and of level 2, and whether each is still active
STORED = """
SELECT substr(node_ref, 9)::bigint AS concept, member_count, top_entities, medoid_chunks,
       coalesce((entity_profile->>'capped')::boolean, true) AS capped
FROM description.passports WHERE corpus_id = %s AND node_ref = ANY(%s)
"""  # `capped`: whether the concept stores fewer entities than it holds, as it does without an entity profile
TERMS = """
SELECT substr(node_ref, 9)::bigint, term, tf FROM description.node_terms WHERE corpus_id = %s AND node_ref = ANY(%s)
"""
ENTITIES = """
SELECT e.entity_id, e.canonical_form, coalesce(n.specificity, 0) FROM entity_api.entities_v1 e
LEFT JOIN graph_api.entity_nodes_v1 n ON n.entity_id = e.entity_id
WHERE e.entity_id = ANY(%s)
"""
SUMMED = """
WITH summed AS (
    SELECT g.community, n.entity_id, sum(n.chunks)::bigint AS chunks
    FROM unnest(%(concepts)s::text[], %(communities)s::bigint[]) AS g (concept, community)
    JOIN description.node_entities n ON n.corpus_id = %(corpus)s AND n.node_ref = g.concept
    GROUP BY 1, 2
)
SELECT s.community, s.entity_id, e.canonical_form, e.label, s.chunks, n.mention_degree FROM summed s
JOIN entity_api.entities_v1 e ON e.entity_id = s.entity_id
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = s.entity_id
"""  # a level's entities by community, each one's frequencies in the member concepts summed (06 §7.3)
VECTORS = """
SELECT v.chunk_id, v.vector::real[], c.text FROM ingestion_api.chunk_vectors_v1 v
JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (v.corpus_id, v.chunk_id)
JOIN pipeline_api.corpus_profiles_v1 b
  ON (b.corpus_id, b.kind, b.profile_id) = (v.corpus_id, 'embedding', v.embedding_profile)
WHERE v.corpus_id = %s AND v.chunk_id = ANY(%s)
"""
ON_BASIS = """
SELECT count(*) FROM description.passports
WHERE corpus_id = %s AND node_ref = ANY(%s) AND basis->>'run_id' = %s AND passport_profile = %s
"""
LEVEL_TERMS = """
INSERT INTO description.node_terms (corpus_id, node_ref, term, tf)
SELECT %(corpus)s, n, t, f FROM unnest(%(nodes)s::text[], %(terms)s::text[], %(tfs)s::integer[]) AS x (n, t, f)
"""
TOTALS = """
INSERT INTO description.term_totals (corpus_id, level, term, f)
SELECT %(corpus)s, %(level)s, term, sum(tf) FROM description.node_terms
WHERE corpus_id = %(corpus)s AND node_ref = ANY(%(refs)s) GROUP BY term
RETURNING term, f
"""  # over the run's communities of the level only (06 §7.3, decision 14)
LINEAGE = "SELECT event, from_ids, to_ids FROM analytics_api.lineage_v1 WHERE run_id = %s ORDER BY ordinal"
STALE = """
UPDATE description.summaries SET state = 'stale'
WHERE (corpus_id, node_ref) = (%s, %s) AND state = 'fresh' AND basis->>'run_id' IS DISTINCT FROM %s
"""  # a summary made from this run's passport already shows the event: a repeat changes nothing (06 §7.6)
NEWER = """
SELECT EXISTS (
    SELECT FROM description.passports
    WHERE corpus_id = %(corpus)s AND node_ref LIKE 'community:%%' AND (basis->>'epoch')::bigint > %(epoch)s
) OR EXISTS (
    SELECT FROM description.applied a JOIN analytics_api.runs_v1 r ON r.run_id = a.run_id
    WHERE a.corpus_id = %(corpus)s AND a.stream = 'communities' AND r.based_on_epoch > %(epoch)s
)
"""  # a newer run without communities leaves no passport, only the stream's marker
ACTIVE = """
SELECT 'community:' || community_id FROM analytics_api.communities_v1 WHERE corpus_id = %(corpus)s AND status = 'active'
"""
ENDED = f"WHERE corpus_id = %(corpus)s AND node_ref LIKE 'community:%%' AND node_ref NOT IN ({ACTIVE})"
APPLY = """
INSERT INTO description.applied (corpus_id, stream, run_id) VALUES (%s, 'communities', %s)
ON CONFLICT (corpus_id, stream) DO UPDATE SET run_id = excluded.run_id
"""


def refresh_communities(task: Task) -> None:
    job, conn = task.job, task.conn
    corpus, profile_id, run_id = job["corpus_id"], job["profile_id"], job["scope"]["id"]
    config = concepts.configured(conn, profile_id)
    found = conn.execute(RUN, (run_id, corpus)).fetchone()
    if found is None:
        raise JobFailed("not_found", f"corpus {corpus} has no completed run {run_id}", retryable=False)
    epoch, current, growth_run = found
    [applied] = conn.execute(concepts.APPLIED, (corpus,)).fetchone() or [0]
    if applied < epoch:  # the join guarantees it; a retry or a manual job may not (06 §7.3)
        raise JobFailed("conflict", f"the concept passports are at epoch {applied}, the run at {epoch}", retryable=True)
    members = conn.execute(MEMBERS, (run_id,)).fetchall()
    basis = {"epoch": epoch, "run_id": run_id}

    def event(updated: int, staled: int, missing: int) -> tuple[str, str, dict[str, Any]]:
        payload = {"scope": "communities", "basis": basis, "nodes_updated": updated, "summaries_staled": staled}
        payload |= {"passport_profile": profile_id, "members_without_parts": missing}
        return concepts.UPDATED, f"run:{run_id}", payload

    if not current and not any(a or b for _, _, a, _, b in members):  # pruned, or every community ended since
        with task.finish([event(0, 0, 0)] if job.get("campaign_id") else []):
            return
    updated = missing = 0
    for level in (1, 2):
        task.check()
        groups: dict[int, list[int]] = defaultdict(list)
        for concept, first, first_active, second, second_active in members:
            if (first_active, second_active)[level - 1]:
                groups[(first, second)[level - 1]].append(concept)
        written, left_out = levelled(task, level, groups, basis, config, growth_run)
        updated, missing = updated + written, missing + left_out
    staled = 0
    task.check()
    with conn.transaction():
        locked(task, epoch)
        for change, _, to_ids in conn.execute(LINEAGE, (run_id,)).fetchall():
            node = f"community:{to_ids[0]}" if to_ids else ""
            if change == "continuation":
                staled += shifted(conn, corpus, node, config["sketch"]["size"])
            elif change in ("expansion", "contraction"):
                staled += conn.execute(STALE, (corpus, node, run_id)).rowcount
        named = {"corpus": corpus}
        conn.execute(f"UPDATE description.summaries SET state = 'closed' {ENDED} AND state <> 'closed'", named)
        staled += summaries.unsourced(conn, corpus, run_id)
        updated += conn.execute(f"DELETE FROM description.passports {ENDED}", named).rowcount
        conn.execute(f"DELETE FROM description.node_terms {ENDED}", named)
    with task.finish([event(updated, staled, missing)]) as tx:
        tx.execute(APPLY, (corpus, run_id))


def locked(task: Task, epoch: int) -> None:
    """The lock of the corpus's term counts; then `LeaseLost` if a newer run's job has written, which only an attempt
    whose lease ran out can meet: a run's job is claimed after the older runs' jobs succeeded (09 §3.1)."""
    corpus = task.job["corpus_id"]
    task.conn.execute(concepts.LOCK, {"corpus": corpus})
    if task.conn.execute(NEWER, {"corpus": corpus, "epoch": epoch}).fetchone() != (False,):
        raise LeaseLost(task.job["job_id"])


def done(conn: psycopg.Connection, corpus: str, refs: list[str], run_id: str, profile_id: str) -> bool:
    """Whether every passport of a level is already on the run's basis under the profile."""
    return bool(refs) and conn.execute(ON_BASIS, (corpus, refs, run_id, profile_id)).fetchone() == (len(refs),)


def levelled(
    task: Task, level: int, groups: dict[int, list[int]], basis: dict[str, Any], config: Any, growth_run: int
) -> tuple[int, int]:
    """A level's passports in one transaction, unless all are on the basis, before the lock or under it; how many it
    wrote, and how many members without stored parts it left out. A level without communities, on the current run, has
    empty counts. The members' centroids and the means their growth read the vectors on are one frame of the basis
    epoch's `growth_run` (`concepts.frame`); a run a regrow switched out has none, and the level is left to the run of
    the switch's epoch. The reads are one snapshot: a concept refresh of a later epoch, on another worker, may commit
    between two of them, and a profile that is not `capped` holds every member's entities."""
    conn, corpus, profile_id = task.conn, task.job["corpus_id"], task.job["profile_id"]
    refs = [f"community:{community}" for community in sorted(groups)]
    if done(conn, corpus, refs, basis["run_id"], profile_id):  # a repeat (06 §7.6)
        return 0, 0
    held = sorted({concept for concepts_ in groups.values() for concept in concepts_})
    limits = config["entities"]
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        named_rows = conn.cursor(row_factory=dict_row)
        stored = {r["concept"]: r for r in named_rows.execute(STORED, (corpus, [f"concept:{c}" for c in held]))}
        framed = concepts.frame(conn, growth_run, list(stored))
        if framed is None:
            return 0, 0
        centroids, means = framed
        terms: dict[int, Counter[str]] = defaultdict(Counter)
        for concept, term, tf in conn.execute(TERMS, (corpus, [f"concept:{c}" for c in stored])).fetchall():
            terms[concept][term] = tf
        shown = sorted({e["entity_id"] for part in stored.values() for e in part["top_entities"]})
        forms = {e: (form, s) for e, form, s in conn.execute(ENTITIES, (shown,)).fetchall()}
        chunks = sorted({m["chunk_id"] for part in stored.values() for m in part["medoid_chunks"]})
        found = conn.execute(VECTORS, (corpus, chunks)).fetchall()
        summed = entities_of(conn, corpus, groups) if "kept_per_node" in limits else None
    read = centred(np.array([v for _, v, _ in found], dtype=np.float64), [t for *_, t in found], means)
    vectors: dict[int, np.ndarray] = dict(zip((chunk for chunk, *_ in found), read, strict=True))
    terms_kept, parts, missing = {}, {}, 0
    for community, members in sorted(groups.items()):
        own = [c for c in members if c in stored]
        missing += len(members) - len(own)
        counts = sum((terms[c] for c in own), Counter[str]())
        frequency = Counter[int]()
        for c in own:
            frequency.update({e["entity_id"]: e["chunks"] for e in stored[c]["top_entities"]})
        ranked = [(e, forms[e][0], n, forms[e][1]) for e, n in frequency.items() if e in forms]
        profile = None  # as under a passport profile without `entities.kept_per_node`
        if summed is not None:  # a lower bound when a member stores fewer entities than it holds, or nothing
            capped = len(own) < len(members) or any(stored[c]["capped"] for c in own)
            memberships = sum(stored[c]["member_count"] for c in own)
            profile = passport.entity_profile(summed[community], memberships, limits["per_label"], capped)
        node = f"community:{community}"
        terms_kept[node] = passport.kept(counts, config["terms"]["kept_per_node"])
        parts[node] = {
            "top_entities": Jsonb(passport.top_entities(ranked, limits["count"])),
            "entity_profile": profile and Jsonb(profile),
            "medoid_chunks": Jsonb(chosen(own, stored, centroids, vectors, config["medoids"])),
            "member_count": len(members),
            "members_sketch": passport.sketch(members, config["sketch"]["size"]),
        }
    with conn.transaction():
        locked(task, basis["epoch"])
        if done(conn, corpus, refs, basis["run_id"], profile_id):  # a later attempt wrote it: this lease ran out
            return 0, 0
        named = {"corpus": corpus, "level": level, "refs": refs}
        conn.execute(
            "DELETE FROM description.node_terms WHERE corpus_id = %(corpus)s AND node_ref = ANY(%(refs)s)", named
        )
        flat = [(node, t, n) for node, kept in terms_kept.items() for t, n in kept.items()]
        conn.execute(
            LEVEL_TERMS,
            named | {"nodes": [r[0] for r in flat], "terms": [r[1] for r in flat], "tfs": [r[2] for r in flat]},
        )
        conn.execute("DELETE FROM description.term_totals WHERE corpus_id = %(corpus)s AND level = %(level)s", named)
        f: dict[str, int] = dict(conn.execute(TOTALS, named).fetchall())
        total = sum(n for *_, n in flat)
        conn.execute(concepts.LEVEL, named | {"nodes": len(refs), "total": total})
        for node, part in parts.items():
            top = passport.top_terms(terms_kept[node], f, total / len(refs), config["terms"]["count"])
            given = {"corpus": corpus, "node": node, "passport_profile": profile_id, "top_terms": Jsonb(top)}
            conn.execute(concepts.PASSPORT, given | part | {"basis": Jsonb(basis)})
    return len(refs), missing


def entities_of(
    conn: psycopg.Connection, corpus: str, groups: dict[int, list[int]]
) -> dict[int, list[tuple[Any, ...]]]:
    """Each community's entities, their counts summed over its member concepts' stored ones, in one read of the level.
    ponytail: the level's rows are in memory, some 400 bytes each, beside its terms: about 7 GB at a hundred thousand
    concepts of today's size; then both reads go by community through a server-side cursor."""
    pairs = [(f"concept:{c}", community) for community, members in groups.items() for c in members]
    named = {"corpus": corpus, "concepts": [c for c, _ in pairs], "communities": [g for _, g in pairs]}
    rows: dict[int, list[tuple[Any, ...]]] = defaultdict(list)
    for community, *row in conn.execute(SUMMED, named):
        rows[community].append(tuple(row))
    return rows


def chosen(
    own: list[int],
    stored: dict[int, DictRow],
    centroids: dict[int, list[float]],
    vectors: dict[int, np.ndarray],
    medoids: dict[str, Any],
) -> list[dict[str, Any]]:
    """The representative chunks among the members' own, nearest the member-count-weighted mean of the members'
    centroids (06 §7.3); `vectors`: the chunks' as the growth read them (`centred`)."""
    weighted = [(stored[c]["member_count"], centroids[c]) for c in own if c in centroids]
    ids = [m["chunk_id"] for c in own for m in stored[c]["medoid_chunks"] if m["chunk_id"] in vectors]
    if not weighted or not ids:
        return []
    weights = np.array([w for w, _ in weighted], dtype=np.float64)
    centroid = weights @ np.array([v for _, v in weighted], dtype=np.float64) / (weights.sum() or 1)
    matrix = np.array([vectors[i] for i in ids], dtype=np.float64)
    return passport.medoids(ids, matrix, centroid, medoids["candidates"], medoids["count"], medoids["diversity"])


def shifted(conn: psycopg.Connection, corpus: str, node: str, size: int) -> bool:
    """A continued community's `fresh` summary turned `stale` when its members shifted beyond its own profile's
    `stale_shift` (DE-7); whether it turned."""
    found = conn.execute(
        "SELECT members_sketch FROM description.passports WHERE (corpus_id, node_ref) = (%s, %s)", (corpus, node)
    ).fetchone()
    return found is not None and concepts.staled(conn, corpus, node, found[0], size)
