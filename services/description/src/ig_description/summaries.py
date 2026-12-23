"""A node's summary claimed, stored or failed (06 §7.5, decision 25): one generation per node, claimed in its row.

A node can be claimed in the states `summaries_v1` gives it: `absent`; `stale`, a `fresh` summary of another `summary`
profile than the bound one included; `failed` once its cool-down has passed since the row's `updated_at`; `fresh` with
`refresh`; `generating` whose claim has expired. The claim is one insert-or-update, so the test and the claim are one
statement on the locked row, and it returns the `generating_until` it wrote. That value is the claim's token: a
take-over of an expired claim writes a later one, read from the clock once the row is locked. The caller passes the
bound profile, so a corpus that binds none is never claimed (06 §6.1). The store and the fail are conditional on the
row still being `generating` with that value, so a writer whose claim was taken over, or whose node was closed
meanwhile, writes nothing. A failed row keeps its earlier text, and until the store an existing row keeps the profile
its text was written under (06 §7.1).
"""

import datetime as dt
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb

NODE = "WHERE (corpus_id, node_ref) = (%(corpus)s, %(node)s) AND state = 'generating' AND generating_until = %(claim)s"
CLAIM = """
INSERT INTO description.summaries AS s (corpus_id, node_ref, state, summary_profile, generating_until)
VALUES (%(corpus)s, %(node)s, 'generating', %(profile)s, clock_timestamp() + %(lease)s)
ON CONFLICT (corpus_id, node_ref) DO UPDATE SET state = 'generating', generating_until = clock_timestamp() + %(lease)s
WHERE s.state = 'stale'
   OR s.state = 'fresh' AND (%(refresh)s OR s.summary_profile <> %(profile)s)
   OR s.state = 'failed' AND s.updated_at + %(cooldown)s <= clock_timestamp()
   OR s.state = 'generating' AND s.generating_until <= clock_timestamp()
RETURNING generating_until
"""
STORE = f"""
UPDATE description.summaries
SET state = %(state)s, title = %(title)s, text = %(text)s, links = %(links)s, members_sketch = %(sketch)s,
    basis = %(basis)s, summary_profile = %(profile)s, origin = %(origin)s, usage = %(usage)s, sources = %(sources)s,
    generated_at = clock_timestamp(), generating_until = NULL, error = NULL
{NODE}
"""
FAIL = f"UPDATE description.summaries SET state = 'failed', error = %(error)s, generating_until = NULL {NODE}"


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
) -> dt.datetime | None:
    """The node claimed for a generation under `profile`, the corpus's bound `summary` profile, for `lease`: the
    claim's token, or None when the node is not to be claimed (another caller holds it, it is `fresh` and `refresh`
    is not set, `failed` within `cooldown`, or `closed`)."""
    given = {"corpus": corpus, "node": node, "profile": profile, "lease": lease, "cooldown": cooldown}
    found = conn.cursor(row_factory=tuple_row).execute(CLAIM, given | {"refresh": refresh}).fetchone()  # any factory
    return None if found is None else found[0]


def store(
    conn: psycopg.Connection, corpus: str, node: str, token: dt.datetime, summary: Summary, state: str = "fresh"
) -> bool:
    """`summary` stored as the node's summary, `fresh` or (its passport having moved on meanwhile, PL-88) `stale`, if
    the claim `token` still holds; whether it did."""
    given = {"corpus": corpus, "node": node, "claim": token, "state": state, "title": summary.title}
    given |= {"text": summary.text}
    given |= {"links": Jsonb(summary.links), "sketch": summary.sketch, "basis": Jsonb(summary.basis)}
    given |= {"profile": summary.profile, "origin": summary.origin, "usage": Jsonb(summary.usage)}
    given["sources"] = None if summary.sources is None else Jsonb(summary.sources)
    return conn.execute(STORE, given).rowcount == 1


def fail(conn: psycopg.Connection, corpus: str, node: str, token: dt.datetime, error: dict[str, Any]) -> bool:
    """The node's summary `failed` with `error`, its earlier text kept, if the claim `token` still holds; whether it
    did. The cool-down counts from this change (06 §7.5)."""
    given = {"corpus": corpus, "node": node, "claim": token, "error": Jsonb(error)}
    return conn.execute(FAIL, given).rowcount == 1
