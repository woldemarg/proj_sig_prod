"""A node's summary claimed, stored or failed (06 §7.5, decision 25): one generation per node, claimed in its row.

A node can be claimed in the states `summaries_v1` gives it: `absent`; `stale`, a `fresh` summary of another `summary`
profile than the bound one included; `failed` once its cool-down has passed since the row's `updated_at`; `fresh` with
`refresh`, or with `upgrade` while a part it read as a passport has a text (PL-140); `generating` whose claim has
expired. The claim is one insert-or-update, so the test and the claim are one statement on the locked row, and it
returns the `generating_until` it wrote. That value is the claim's token: a take-over of an expired claim writes a later
one, read from the clock once the row is locked. The caller passes the bound profile, so a corpus that binds none is
never claimed (06 §6.1). The store and the fail are conditional on the row still being `generating` with that value, so
a writer whose claim was taken over, or whose node was closed meanwhile, writes nothing. A failed row keeps its earlier
text, and until the store an existing row keeps the profile its text was written under (06 §7.1)."""

import datetime as dt
from dataclasses import dataclass
from typing import Any, NamedTuple

import psycopg
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

NODE = "WHERE (corpus_id, node_ref) = (%(corpus)s, %(node)s) AND state = 'generating' AND generating_until = %(claim)s"
CLAIM = """
INSERT INTO description.summaries AS s (corpus_id, node_ref, state, summary_profile, generating_until)
VALUES (%(corpus)s, %(node)s, 'generating', %(profile)s, clock_timestamp() + %(lease)s)
ON CONFLICT (corpus_id, node_ref) DO UPDATE SET state = 'generating', generating_until = clock_timestamp() + %(lease)s
WHERE {rule}
RETURNING generating_until, (SELECT a.run_id::text FROM description.applied a
                             WHERE (a.corpus_id, a.stream) = (s.corpus_id, 'communities'))
"""
UNWRITTEN = """s.state = 'stale' OR s.state = 'fresh' AND (%(refresh)s OR s.summary_profile <> %(profile)s)
   OR s.state = 'failed' AND s.updated_at + %(cooldown)s <= clock_timestamp()
   OR s.state = 'generating' AND s.generating_until <= clock_timestamp()"""
# `summaries_v1`'s `upgradable` (migration 0040), which this repeats on the locked row: the view would read it as the
# statement began, before a rewrite
UPGRADABLE = """s.state = 'fresh' AND s.summary_profile = %(profile)s AND EXISTS (
        SELECT FROM jsonb_array_elements(s.sources) AS source
        JOIN description.summaries p ON (p.corpus_id, p.node_ref) = (s.corpus_id, source->>'ref')
        WHERE source->>'as' = 'passport' AND p.state = 'fresh' AND p.summary_profile = s.summary_profile)"""
# A `fresh` description of which a source is no longer part of the node: a topic's document without a chunk in it that
# is current at the newest epoch, a community's part that is not among its parts in the run
UNSOURCED = """
UPDATE description.summaries s SET state = 'stale'
WHERE s.corpus_id = %(corpus)s AND s.node_ref {nodes} AND s.state = 'fresh' AND EXISTS (
    SELECT FROM jsonb_array_elements(s.sources) AS source CROSS JOIN LATERAL (
        SELECT split_part(source->>'ref', ':', 1), split_part(source->>'ref', ':', 2),
               split_part(s.node_ref, ':', 2)::bigint
    ) AS r (kind, id, node)
    WHERE NOT CASE r.kind
        WHEN 'concept' THEN EXISTS (
            SELECT FROM analytics_api.community_members_v1 m
            WHERE (m.run_id, m.concept_id, m.community_id) = (%(run)s::uuid, r.id::bigint, r.node))
        WHEN 'community' THEN EXISTS (
            SELECT FROM analytics_api.communities_v1 c
            WHERE (c.run_id, c.community_id, c.parent_id) = (%(run)s::uuid, r.id::bigint, r.node))
        ELSE s.node_ref LIKE 'community:%%' OR EXISTS (
            SELECT FROM ingestion_api.chunks_v1 c JOIN graph_api.chunk_concepts_v1 m USING (corpus_id, chunk_id)
            WHERE (c.corpus_id, c.document_id, m.concept_id) = (s.corpus_id, r.id::uuid, r.node)
                AND c.batch_seq IS NOT NULL AND coalesce(c.retired_batch_seq > (  -- a batch only sealed is not read yet
                    SELECT max(e.through_batch_seq) FROM graph_api.epochs_v1 e WHERE e.corpus_id = s.corpus_id), true))
    END)
"""
STORE = f"""
UPDATE description.summaries
SET state = %(state)s, title = %(title)s, text = %(text)s, links = %(links)s, members_sketch = %(sketch)s,
    basis = %(basis)s, summary_profile = %(profile)s, origin = %(origin)s, usage = %(usage)s, sources = %(sources)s,
    generated_at = clock_timestamp(), generating_until = NULL, error = NULL
{NODE}
"""
OUTAGE = "d.error->>'code' NOT IN ('content_rejected', 'not_found')"  # not the model's nor the node's own reason
BROKEN = f"""
SELECT d.error FROM description.summaries d
WHERE d.corpus_id = %(corpus)s AND d.node_ref = ANY(%(nodes)s) AND d.state = 'failed' AND {OUTAGE} LIMIT 1
"""
HELD = """
SELECT node_ref, generating_until > clock_timestamp() FROM description.summaries
WHERE corpus_id = %s AND node_ref = ANY(%s) AND state = 'generating'
"""
RENEW = f"""
UPDATE description.summaries SET generating_until = clock_timestamp() + %(lease)s {NODE} RETURNING generating_until
"""
FAIL = f"""
UPDATE description.summaries s SET error = %(error)s, generating_until = NULL, state = CASE
    WHEN %(failed)s = 'fresh' AND NOT EXISTS (  -- a run's refresh has begun or ended since, and passed the row by
        SELECT FROM description.passports p
        WHERE (p.corpus_id, p.node_ref, p.basis->>'run_id') = (s.corpus_id, s.node_ref, %(run)s)) THEN 'stale'
    ELSE %(failed)s END
{NODE}
"""


class Claim(NamedTuple):
    """A claim on a row, by the `generating_until` it wrote."""

    until: dt.datetime
    failed: str = "failed"  # the state a failure leaves: `fresh` for an upgrade, whose earlier text is still true
    run: str | None = None  # the last run whose refresh of the communities had ended at the claim


@dataclass(frozen=True)
class Summary:
    """A generation's valid result (06 §7.5, step 5)."""

    title: str
    text: str
    links: list[str]  # the node references the summary links to, possibly none
    sketch: list[int]  # the member sketch of the passport the context was built from
    basis: dict[str, Any]  # that passport's basis
    profile: str  # the `summary` profile it was generated under
    origin: str  # `prewarm` or `on_demand`
    usage: dict[str, int]  # the gateway's usage; under version 3 its checks' misses too
    sources: list[dict[str, Any]] | None = None  # what the text's marks name (version 3)


def claim(
    conn: psycopg.Connection,
    corpus: str,
    node: str,
    profile: str,
    lease: dt.timedelta,
    cooldown: dt.timedelta,
    refresh: bool = False,
    upgrade: bool = False,
) -> Claim | None:
    """The node claimed for a generation under `profile`, the corpus's bound `summary` profile, for `lease`: the
    claim, or None when the node is not to be claimed (another caller holds it, it is `fresh` and neither `refresh` is
    set nor, with `upgrade`, it is `upgradable`, `failed` within `cooldown`, or `closed`)."""
    given = {"corpus": corpus, "node": node, "profile": profile, "lease": lease, "cooldown": cooldown}
    given["refresh"] = refresh
    cur = conn.cursor(row_factory=tuple_row)  # whatever the connection's own
    for rule, failed in ((UNWRITTEN, "failed"), (UPGRADABLE, "fresh"))[: 1 + upgrade]:
        if found := cur.execute(CLAIM.format(rule=rule), given).fetchone():
            return Claim(found[0], failed, found[1])
    return None


def renew(conn: psycopg.Connection, corpus: str, node: str, token: Claim, lease: dt.timedelta) -> Claim | None:
    """The claim `token` for another `lease` from now, or None when it no longer holds."""
    given = {"corpus": corpus, "node": node, "claim": token.until, "lease": lease}
    found = conn.cursor(row_factory=tuple_row).execute(RENEW, given).fetchone()
    return None if found is None else token._replace(until=found[0])


def store(
    conn: psycopg.Connection, corpus: str, node: str, token: Claim, summary: Summary, state: str = "fresh"
) -> bool:
    """`summary` stored as the node's summary, `fresh` or (its passport having moved on meanwhile, PL-88) `stale`, if
    the claim `token` still holds; whether it did."""
    given = {"corpus": corpus, "node": node, "claim": token.until, "state": state, "title": summary.title}
    given |= {"text": summary.text}
    given |= {"links": Jsonb(summary.links), "sketch": summary.sketch, "basis": Jsonb(summary.basis)}
    given |= {"profile": summary.profile, "origin": summary.origin, "usage": Jsonb(summary.usage)}
    given["sources"] = None if summary.sources is None else Jsonb(summary.sources)
    return conn.execute(STORE, given).rowcount == 1


def unsourced(conn: psycopg.Connection, corpus: str, run: str | None, node: str | None = None) -> int:
    """The `fresh` descriptions, `node`'s or every community's, turned `stale` because a source is no longer part of
    their node (06 §7.1, PL-140), a community's parts read in `run`; how many. One without sources is not touched."""
    query = UNSOURCED.format(nodes="LIKE 'community:%%'" if node is None else "= %(node)s")
    return conn.execute(query, {"corpus": corpus, "run": run, "node": node}).rowcount


def fail(conn: psycopg.Connection, corpus: str, node: str, token: Claim, error: dict[str, Any]) -> bool:
    """The node's summary `failed` with `error`, its earlier text kept, if the claim `token` still holds; whether it
    did. The cool-down counts from this change (06 §7.5). An upgrade that failed leaves its row `fresh` with the
    `error` beside its text, or `stale` when the node's passport is of another run than the last one refreshed at the
    claim: that run's refresh passes a `generating` row by (PL-140)."""
    given = {"corpus": corpus, "node": node, "claim": token.until, "failed": token.failed, "error": Jsonb(error)}
    given["run"] = token.run
    return conn.execute(FAIL, given).rowcount == 1
