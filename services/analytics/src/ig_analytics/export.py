"""The export of a run (05 §7.2 step 2; PL-54, PL-68): the newest epoch's graph in one read-only snapshot at repeatable
read, under a statement timeout, bounded by that epoch's batch `B`. A concept created after `B` and a membership
assigned after `B` are left out, and so is a pair with an end outside the exported concepts. A chunk retired at or
before `B` has no membership left, since the latent layer has applied `B`, so the membership bound is the chunk's
test too. Values the graph changes in place (statuses, member counts, weights, specificities) are the newest.

With the profile's entity term (05 AN-2; PL-129) the holdings take the hub anchors too, and the export holds what
the term's weight reads besides: each held anchor's chunks `d_a`, the corpus's chunks `N`, recovered as the integer
`expm1(specificity) · d_a`, since a specificity is `ln(1 + N / d_a)`, and each concept's chunks `M_u`.

Under adaptive centring (04 §3.3, step 3c) it holds the frame of the epoch's growth run as `graph_api.growth_runs_v1`
publishes it, in the same snapshot: none after a regrow's switch, whose run is no longer the active one."""

import dataclasses
import math

import psycopg

EPOCH = """
SELECT epoch, through_batch_seq, growth_run FROM graph_api.epochs_v1
WHERE corpus_id = %(corpus)s ORDER BY epoch DESC LIMIT 1
"""
CONCEPTS = """
SELECT concept_id, member_count FROM graph_api.concepts_v1
WHERE corpus_id = %(corpus)s AND status = 'active' AND created_batch_seq <= %(through)s ORDER BY concept_id
"""
RELATED = """
SELECT concept_lo, concept_hi, weight FROM graph_api.concept_related_v1 WHERE corpus_id = %(corpus)s ORDER BY 1, 2
"""  # the weight is the cosine of the two centroids (04 §5)
ANCHORS = """
SELECT entity_id, specificity FROM graph_api.entity_nodes_v1
WHERE corpus_id = %(corpus)s AND anchor_status = 'bridging' ORDER BY entity_id
"""
HOLDINGS = """
SELECT m.concept_id, e.entity_id, count(*) FROM graph_api.chunk_concepts_v1 m
JOIN graph_api.chunk_entities_v1 e ON e.corpus_id = m.corpus_id AND e.chunk_id = m.chunk_id AND e.link_type = 'mention'
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = e.entity_id AND n.anchor_status = ANY(%(held)s)
WHERE m.corpus_id = %(corpus)s AND m.assigned_batch_seq <= %(through)s GROUP BY 1, 2 ORDER BY 1, 2
"""  # f(u, a): the chunks of a concept that mention an anchor held: a bridging one, or a hub too under the term
COMENTION = """
SELECT entity_lo, entity_hi FROM graph_api.entity_comention_v1 WHERE corpus_id = %(corpus)s ORDER BY 1, 2
"""
REDIRECTS = """
SELECT from_concept_id, to_concept_id FROM graph_api.concept_redirects_v1 WHERE corpus_id = %(corpus)s ORDER BY 1, 2
"""  # the previous run's concepts to their successors (05 §7.2 step 4, §7.3)
DEGREES = """
SELECT entity_id, mention_degree, specificity FROM graph_api.entity_nodes_v1
WHERE corpus_id = %(corpus)s AND anchor_status = ANY(%(held)s) ORDER BY entity_id
"""
MEMBERS = """
SELECT concept_id, count(*) FROM graph_api.chunk_concepts_v1
WHERE corpus_id = %(corpus)s AND assigned_batch_seq <= %(through)s GROUP BY 1 ORDER BY 1
"""  # M_u: a concept's chunks, each once by the key
CENTRING = "SELECT shifts, centring FROM graph_api.growth_runs_v1 WHERE growth_run = %(run)s AND centring IS NOT NULL"
STATEMENTS = (EPOCH, CONCEPTS, RELATED, ANCHORS, HOLDINGS, COMENTION, REDIRECTS, DEGREES, MEMBERS, CENTRING)


@dataclasses.dataclass(frozen=True)
class Export:
    epoch: int  # the run's `based_on_epoch`
    growth_run: int
    concepts: dict[int, int]  # the active concepts and their member counts
    related: list[tuple[int, int, float]]  # related pairs and their cosine
    anchors: dict[int, float]  # the bridging anchors, isolated ones included, and their specificity, `idf(a)`
    holdings: list[tuple[int, int, int]]  # concept, anchor, `f(u, a)`, of the hub anchors too under the term
    comention: list[tuple[int, int]]  # the co-mention pairs between bridging anchors (05 §7.4)
    redirects: dict[int, list[int]] = dataclasses.field(default_factory=dict)  # a concept to its successors
    degrees: dict[int, int] = dataclasses.field(default_factory=dict)  # the term's: a held anchor's chunks, `d_a`
    chunks: int = 0  # the term's: the corpus's chunks, `N`
    members: dict[int, int] = dataclasses.field(default_factory=dict)  # the term's: a concept's chunks, `M_u`
    centring: dict[str, float] | None = None  # the run's frame: `shifts`, `prior_weight`, `pending_drift`


def read(conn: psycopg.Connection, corpus: str, timeout: float, term: bool = False) -> Export | None:
    """The export of the corpus's newest epoch, each statement at most `timeout` seconds, with the entity `term`'s
    inputs or without; None without an epoch."""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(max(1, round(timeout * 1000))),))
        named: dict[str, object] = {"corpus": corpus, "held": ["bridging", "hub"] if term else ["bridging"]}
        epoch = conn.execute(EPOCH, named).fetchone()
        if epoch is None:
            return None
        named["through"], named["run"] = epoch[1], epoch[2]
        concepts: dict[int, int] = dict(conn.execute(CONCEPTS, named).fetchall())
        anchors: dict[int, float] = dict(conn.execute(ANCHORS, named).fetchall())
        related = [(lo, hi, w) for lo, hi, w in conn.execute(RELATED, named) if lo in concepts and hi in concepts]
        holdings = [(u, a, f) for u, a, f in conn.execute(HOLDINGS, named) if u in concepts]
        pairs = [(lo, hi) for lo, hi in conn.execute(COMENTION, named) if lo in anchors and hi in anchors]
        redirects: dict[int, list[int]] = {}
        for concept, successor in conn.execute(REDIRECTS, named):
            redirects.setdefault(concept, []).append(successor)
        nodes = conn.execute(DEGREES, named).fetchall() if term else []
        members = {u: m for u, m in conn.execute(MEMBERS, named) if u in concepts} if term else {}
        frame = conn.execute(CENTRING, named).fetchone()
    degrees = {a: d for a, d, _ in nodes}
    chunks = round(math.expm1(nodes[0][2]) * nodes[0][1]) if nodes else 0
    centring = None if frame is None else {"shifts": frame[0]} | frame[1]
    return Export(
        epoch[0], epoch[2], concepts, related, anchors, holdings, pairs, redirects, degrees, chunks, members, centring
    )
