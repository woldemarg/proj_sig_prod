"""Search (07 §7.3): the `hybrid`, `bridge` and `lexical` modes over the read contracts, with the prototype's bridge
query (`v4_entity_bridges/query.py`) ported.

The candidates are the dense and the lexical top `n` of the corpus's current chunks. A candidate's dense score is its
cosine to the query, read by key for one that only the lexical list holds; its lexical score is its share of the best
one, 0 outside the list. `hybrid` adds `HYBRID` times the lexical share to the cosine, the prototype's fusion.
`bridge` does the same with `BASE` for its base ranking. The base's best `SEEDS` chunks are the seeds. One statement
finds the bridged chunks: those that share with a seed a bridging name the question does not hold. It also returns
their cosines to the query and their inner products with the seeds' residual queries. A bridged chunk scores its
base, or its cosine if it is no candidate, plus `LAM` times its best inner product with a residual query. The seeds
stay first, and every other candidate keeps its base. Ties break by `chunk_id`. The constants are the validated
configuration (07 §7.3; PL-45).
"""

import json
from dataclasses import dataclass, replace
from typing import Any, Literal

import numpy as np
from ig_common.forms import word_grams
from ig_common.http import Conn

Mode = Literal["hybrid", "bridge", "lexical"]
HYBRID, BASE, LAM, SEEDS = 0.3, 0.1, 0.2, 2  # hybrid's lexical weight, the bridge base's, the bonus weight, the seeds

# The corpus's bound embedding and resolution profiles: the query's vector, the question's names.
PROFILES = """
SELECT b.kind, b.profile_id, p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p
    USING (profile_id)
WHERE b.corpus_id = %(corpus)s AND b.kind IN ('embedding', 'resolution')
"""
LEXICAL = "SELECT chunk_id, score FROM ingestion_api.lexical_search_v1(%(corpus)s, %(text)s, %(n)s)"
DENSE = "SELECT chunk_id, cosine FROM ingestion_api.dense_search_v1(%(corpus)s, %(query)s::public.vector, %(n)s)"
# Chunks' cosines to the query and their vectors, by key, as `dense_search_v1` computes the cosine.
VECTORS = """
SELECT chunk_id, 1 - (vector OPERATOR(public.<=>) %(query)s::public.vector) AS cosine, vector::text AS vector
FROM ingestion_api.chunk_vectors_v1
WHERE corpus_id = %(corpus)s AND embedding_profile = %(profile)s AND chunk_id = ANY(%(chunks)s::bigint[])
"""
# The current chunks that share with a seed a bridging name whose form the question does not hold (the prototype's
# `EntityGraph.bridges`), the seeds among them; each with the names it shares, its cosine to the query and its best
# inner product with a residual query (the vectors are unit length).
BRIDGE = """
WITH names AS (
    SELECT DISTINCT l.entity_id FROM graph_api.chunk_entities_v1 l JOIN graph_api.entity_nodes_v1 n USING (entity_id)
    WHERE l.corpus_id = %(corpus)s AND l.chunk_id = ANY(%(seeds)s::bigint[]) AND l.link_type = 'name'
        AND n.name_status = 'bridging'
        AND NOT EXISTS (SELECT FROM entity_api.forms_v1 f WHERE f.corpus_id = %(corpus)s
                        AND f.form_words = ANY(%(grams)s::text[]) AND f.entity_id = l.entity_id)
), bridged AS (
    SELECT l.chunk_id, array_agg(l.entity_id ORDER BY l.entity_id) AS via
    FROM graph_api.chunk_entities_v1 l JOIN names USING (entity_id)
    WHERE l.corpus_id = %(corpus)s AND l.link_type = 'name'
    GROUP BY l.chunk_id
)
SELECT b.chunk_id, b.via, 1 - (v.vector OPERATOR(public.<=>) %(query)s::public.vector) AS cosine,
       (SELECT max(-(v.vector OPERATOR(public.<#>) p.probe::public.vector)) FROM unnest(%(probes)s::text[]) AS p(probe))
           AS bonus
FROM bridged b
JOIN ingestion_api.chunks_v1 c ON (c.corpus_id, c.chunk_id) = (%(corpus)s, b.chunk_id)
JOIN ingestion_api.chunk_vectors_v1 v ON (v.corpus_id, v.chunk_id, v.embedding_profile) = (%(corpus)s, b.chunk_id,
    %(profile)s)
WHERE c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
"""
SNIPPETS = """
SELECT chunk_id, left(text, 200) AS snippet FROM ingestion_api.chunks_v1
WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(chunks)s::bigint[])
"""


@dataclass(frozen=True)
class Hit:
    """A chunk's score and its parts: the cosine, the lexical score as `lexical_search_v1` gives it, and what the
    bridge adds; for a bridge, the entities it came through."""

    chunk_id: int
    score: float
    role: Literal["seed", "bridge", "base"] = "base"
    dense: float | None = None
    lexical: float | None = None
    bonus: float | None = None
    via: list[int] | None = None


def best(hits: dict[int, Hit], k: int) -> list[Hit]:
    """The `k` best, ties by `chunk_id` (the prototype's `order` on the gate corpus, imported in passage order)."""
    return sorted(hits.values(), key=lambda hit: (-hit.score, hit.chunk_id))[:k]


def probes(query: np.ndarray, seeds: np.ndarray) -> np.ndarray:
    """(seeds, d): per seed vector, the query without its component along the seed, unit length; a zero vector stays
    zero (the prototype's `residual_queries` and `unit`)."""
    residual = query - (seeds @ query)[:, None] * seeds
    norm = np.linalg.norm(residual, axis=1, keepdims=True)
    unit: np.ndarray = np.zeros_like(residual)
    np.divide(residual, norm, out=unit, where=norm > 0)
    return unit


def pinned(
    conn: Conn, named: dict[str, Any], base: dict[int, Hit], seeds: list[int], query: np.ndarray, grams: list[str]
) -> dict[int, Hit]:
    """`base` ranked by the bridge query from `seeds` (the prototype's `pinned_ranking`): the seeds first, at their
    base plus `LAM` + 1; a bridged chunk at its base, or its cosine if `base` lacks it, plus `LAM` times its bonus;
    every other chunk at its base. `grams` are the question's word sequences, whose names do not bridge."""
    vectors = {row["chunk_id"]: json.loads(row["vector"]) for row in conn.execute(VECTORS, named | {"chunks": seeds})}
    residual = [str(probe.tolist()) for probe in probes(query, np.array([vectors[seed] for seed in seeds]))]
    ranked = dict(base)
    for row in conn.execute(BRIDGE, named | {"seeds": seeds, "grams": grams, "probes": residual}):
        hit = base.get(row["chunk_id"]) or Hit(row["chunk_id"], row["cosine"], dense=row["cosine"])  # lexical 0
        bonus = LAM * row["bonus"]
        ranked[hit.chunk_id] = replace(hit, score=hit.score + bonus, role="bridge", bonus=bonus, via=row["via"])
    for seed in seeds:  # `LAM` + 1 tops any bonus: an inner product of unit vectors is at most 1
        ranked[seed] = replace(base[seed], score=base[seed].score + LAM + 1, role="seed", bonus=LAM + 1)
    return ranked


def find(
    conn: Conn,
    corpus: str,
    text: str,
    mode: Mode,
    query: list[float] | None,
    profile: str | None,
    longest: int | None,
    n: int,
    k: int,
) -> list[Hit]:
    """The `k` best chunks of `corpus` for the question `text` in `mode` over `n` candidates of each list. `query` is
    the question's vector under the embedding profile `profile`; without it the search is lexical. `longest` is the
    resolution profile's `max_form_words`, or None if the corpus binds none."""
    named = {"corpus": corpus, "text": text, "n": n, "profile": profile, "query": str(query)}
    lexical = {row["chunk_id"]: row["score"] for row in conn.execute(LEXICAL, named)}
    if query is None or mode == "lexical":
        return best({chunk: Hit(chunk, score, lexical=score) for chunk, score in lexical.items()}, k)
    dense = {row["chunk_id"]: row["cosine"] for row in conn.execute(DENSE, named)}
    alone = [chunk for chunk in lexical if chunk not in dense]
    dense |= {row["chunk_id"]: row["cosine"] for row in conn.execute(VECTORS, named | {"chunks": alone})}
    top = max(lexical.values(), default=0.0)
    weight = HYBRID if mode == "hybrid" else BASE
    hits = {}
    for chunk, cosine in dense.items():
        share = lexical.get(chunk, 0.0) / top if top > 0 else 0.0  # no lexical match: no lexical part
        hits[chunk] = Hit(chunk, cosine + weight * share, dense=cosine, lexical=lexical.get(chunk))
    if mode == "bridge" and (seeds := [hit.chunk_id for hit in best(hits, SEEDS)]):
        grams = sorted(word_grams(text, longest)) if longest else []
        hits = pinned(conn, named, hits, seeds, np.array(query), grams)
    return best(hits, k)
