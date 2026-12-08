"""The export of a run (05 §7.2 step 2; PL-54, PL-68): the newest epoch's graph in one read-only snapshot at repeatable
read, under a statement timeout, bounded by that epoch's batch `B`. A concept created after `B` and a membership
assigned after `B` are left out, and so is a pair with an end outside the exported concepts. A chunk retired at or
before `B` has no membership left, since the latent layer has applied `B`, so the membership bound is the chunk's
test too. Values the graph changes in place (statuses, member counts, weights, specificities) are the newest."""

import dataclasses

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
JOIN graph_api.entity_nodes_v1 n ON n.entity_id = e.entity_id AND n.anchor_status = 'bridging'
WHERE m.corpus_id = %(corpus)s AND m.assigned_batch_seq <= %(through)s GROUP BY 1, 2 ORDER BY 1, 2
"""  # f(u, a): the chunks of a concept that mention a bridging anchor
COMENTION = """
SELECT entity_lo, entity_hi FROM graph_api.entity_comention_v1 WHERE corpus_id = %(corpus)s ORDER BY 1, 2
"""
REDIRECTS = """
SELECT from_concept_id, to_concept_id FROM graph_api.concept_redirects_v1 WHERE corpus_id = %(corpus)s ORDER BY 1, 2
"""  # the previous run's concepts to their successors (05 §7.2 step 4, §7.3)
STATEMENTS = (EPOCH, CONCEPTS, RELATED, ANCHORS, HOLDINGS, COMENTION, REDIRECTS)


@dataclasses.dataclass(frozen=True)
class Export:
    epoch: int  # the run's `based_on_epoch`
    through: int  # its batch, `B`
    growth_run: int
    concepts: dict[int, int]  # the active concepts and their member counts
    related: list[tuple[int, int, float]]  # related pairs and their cosine
    anchors: dict[int, float]  # the bridging anchors, isolated ones included, and their specificity, `idf(a)`
    holdings: list[tuple[int, int, int]]  # concept, anchor, `f(u, a)`
    comention: list[tuple[int, int]]  # the co-mention pairs between bridging anchors (05 §7.4)
    redirects: dict[int, list[int]] = dataclasses.field(default_factory=dict)  # a concept to its successors


def read(conn: psycopg.Connection, corpus: str, timeout: float) -> Export | None:
    """The export of the corpus's newest epoch, each statement at most `timeout` seconds; None without an epoch."""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (str(max(1, round(timeout * 1000))),))
        named = {"corpus": corpus}
        epoch = conn.execute(EPOCH, named).fetchone()
        if epoch is None:
            return None
        named["through"] = epoch[1]
        concepts: dict[int, int] = dict(conn.execute(CONCEPTS, named).fetchall())
        anchors: dict[int, float] = dict(conn.execute(ANCHORS, named).fetchall())
        related = [(lo, hi, w) for lo, hi, w in conn.execute(RELATED, named) if lo in concepts and hi in concepts]
        holdings = [(u, a, f) for u, a, f in conn.execute(HOLDINGS, named) if u in concepts]
        pairs = [(lo, hi) for lo, hi in conn.execute(COMENTION, named) if lo in anchors and hi in anchors]
        redirects: dict[int, list[int]] = {}
        for concept, successor in conn.execute(REDIRECTS, named):
            redirects.setdefault(concept, []).append(successor)
    return Export(epoch[0], epoch[1], epoch[2], concepts, related, anchors, holdings, pairs, redirects)
