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

Inside a scope both lists are the scope's best `n`, the lexical one with the corpus's scores, and so are the seeds; a
bridge lies in the scope, or anywhere when the search is to reach the corpus.

Several questions of one request are each ranked as one alone is. Outside a scope their dense lists come from one
statement, which reads the corpus's vectors once for all of them (`dense_searches_v1`).

ponytail: every hit of the corpus is scored and the scope kept of them, and the scope's vectors are read one by one; a
lexical function that takes the scope's condition, and a vector index, when a scope of that size is too slow.
"""

import json
from dataclasses import dataclass, replace
from typing import Any, Literal

import numpy as np
from ig_common.forms import word_grams
from ig_common.http import Conn

from ig_navigation.scope import BRIEF, DOCUMENTS, Compiled

Mode = Literal["hybrid", "bridge", "lexical"]
Reach = Literal["scope", "corpus"]  # where the bridges of a scoped search may lie
HYBRID, BASE, LAM, SEEDS = 0.3, 0.1, 0.2, 2  # hybrid's lexical weight, the bridge base's, the bonus weight, the seeds
ASKED = 12  # questions at most that one request searches for

# The corpus's bound embedding and resolution profiles: the query's vector, the question's names.
PROFILES = """
SELECT b.kind, b.profile_id, p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p
    USING (profile_id)
WHERE b.corpus_id = %(corpus)s AND b.kind IN ('embedding', 'resolution')
"""
LEXICAL = "SELECT chunk_id, score FROM ingestion_api.lexical_search_v1(%(corpus)s, %(text)s, %(n)s)"
DENSE = "SELECT chunk_id, cosine FROM ingestion_api.dense_search_v1(%(corpus)s, %(query)s::public.vector, %(n)s)"
DENSES = "SELECT * FROM ingestion_api.dense_searches_v1(%(corpus)s, %(queries)s::public.vector[], %(n)s)"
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
PASSAGES = f"""
SELECT chunk_id, text, (SELECT {BRIEF} FROM {DOCUMENTS} d WHERE document_id = c.document_id) AS document
FROM ingestion_api.chunks_v1 c WHERE corpus_id = %(corpus)s AND chunk_id = ANY(%(chunks)s::bigint[])
"""


def listed(scope: Compiled, dense: bool) -> str:
    """The statement of a scope's candidates, its `n` best by the corpus's lexical scores and, if `dense`, by cosine: a
    row for each in each list, or one of neither, with the scope's size. The function gives every hit, since the
    corpus's best may all lie outside; the scope is kept of them by grouping, no join that a planner without
    statistics could turn into a loop."""
    cosines = """UNION ALL SELECT chunk_id, NULL, 1 - distance FROM (
            SELECT v.chunk_id, v.distance FROM scope s CROSS JOIN LATERAL (
                SELECT chunk_id, vector OPERATOR(public.<=>) %(query)s::public.vector AS distance
                FROM ingestion_api.chunk_vectors_v1
                WHERE corpus_id = %(corpus)s AND embedding_profile = %(profile)s AND chunk_id = s.chunk_id OFFSET 0) v
            ORDER BY v.distance, v.chunk_id LIMIT %(n)s) d"""
    return f"""
WITH {scope.ctes}, lexical AS (
    SELECT chunk_id, max(score) AS score FROM (
        SELECT chunk_id, score, false AS held
        FROM ingestion_api.lexical_search_v1(%(corpus)s, %(text)s, 2147483647)
        UNION ALL SELECT chunk_id, NULL, true FROM scope) h
    GROUP BY chunk_id HAVING bool_or(held) AND max(score) IS NOT NULL
    ORDER BY 2 DESC, chunk_id LIMIT %(n)s
), found (chunk_id, score, cosine) AS (
    SELECT chunk_id, score, NULL::float8 FROM lexical {cosines if dense else ""}
)
SELECT to_jsonb(z) AS scope_size, f.* FROM scope_size z LEFT JOIN found f ON true
"""


def bridging(scope: Compiled) -> str:
    """`BRIDGE`, each chunk with whether it lies in the scope."""
    held = "b.chunk_id IN (SELECT chunk_id FROM scope) AS in_scope"
    return f"WITH {scope.ctes} SELECT b.*, {held} FROM ({BRIDGE}) b"


@dataclass(frozen=True)
class Hit:
    """A chunk's score and its parts: the cosine, the lexical score as `lexical_search_v1` gives it, and what the
    bridge adds; for a bridge, the entities it came through; whether it lies in the scope that was searched."""

    chunk_id: int
    score: float
    role: Literal["seed", "bridge", "base"] = "base"
    dense: float | None = None
    lexical: float | None = None
    bonus: float | None = None
    via: list[int] | None = None
    in_scope: bool = True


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
    conn: Conn,
    named: dict[str, Any],
    base: dict[int, Hit],
    seeds: list[int],
    query: np.ndarray,
    grams: list[str],
    scope: Compiled | None = None,
    reach: Reach = "scope",
) -> dict[int, Hit]:
    """`base` ranked by the bridge query from `seeds` (the prototype's `pinned_ranking`): the seeds first, at their
    base plus `LAM` + 1; a bridged chunk at its base, or its cosine if `base` lacks it, plus `LAM` times its bonus;
    every other chunk at its base. `grams` are the question's word sequences, whose names do not bridge. With a
    `scope`, whose parameters `named` holds, a bridge outside it is dropped unless `reach` is the corpus."""
    vectors = {row["chunk_id"]: json.loads(row["vector"]) for row in conn.execute(VECTORS, named | {"chunks": seeds})}
    residual = [str(probe.tolist()) for probe in probes(query, np.array([vectors[seed] for seed in seeds]))]
    ranked = dict(base)
    statement = bridging(scope) if scope else BRIDGE
    for row in conn.execute(statement, named | {"seeds": seeds, "grams": grams, "probes": residual}):
        held = row.get("in_scope", True)
        if not held and reach == "scope":
            continue
        new = Hit(row["chunk_id"], row["cosine"], dense=row["cosine"], in_scope=held)  # lexical 0
        hit = base.get(new.chunk_id, new)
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
    scope: Compiled | None = None,
    reach: Reach = "scope",
    nearest: dict[int, float] | None = None,
) -> tuple[list[Hit], dict[str, Any] | None]:
    """The `k` best chunks of `corpus`, or of its `scope`, for the question `text` in `mode` over `n` candidates of each
    list, and the scope's size. `query` is the question's vector under the embedding profile `profile`; without it the
    search is lexical. `longest` is the resolution profile's `max_form_words`, or None if the corpus binds none. The
    bridges of a scoped search lie where `reach` says. `nearest` is the corpus's dense list for `query` where the
    caller has read it."""
    named = {"corpus": corpus, "text": text, "n": n, "profile": profile, "query": str(query)}
    by_vector, size = query is not None and mode != "lexical", None
    if scope:
        named |= scope.params
        rows = conn.execute(listed(scope, by_vector), named).fetchall()
        size = rows[0]["scope_size"]
        lexical = {row["chunk_id"]: row["score"] for row in rows if row["score"] is not None}
        dense = {row["chunk_id"]: row["cosine"] for row in rows if row["cosine"] is not None}
    else:
        lexical = {row["chunk_id"]: row["score"] for row in conn.execute(LEXICAL, named)}
        dense = dict(nearest or {})
        if by_vector and nearest is None:
            dense = {row["chunk_id"]: row["cosine"] for row in conn.execute(DENSE, named)}
    if not by_vector:
        hits = {chunk: Hit(chunk, score, lexical=score) for chunk, score in lexical.items()}
        return best(hits, k), size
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
        hits = pinned(conn, named, hits, seeds, np.array(query), grams, scope, reach)
    return best(hits, k), size


def find_each(
    conn: Conn,
    corpus: str,
    texts: list[str],
    mode: Mode,
    queries: list[list[float] | None],
    profile: str | None,
    longest: int | None,
    n: int,
    k: int,
    scope: Compiled | None = None,
    reach: Reach = "scope",
) -> list[tuple[list[Hit], dict[str, Any] | None]]:
    """What `find` gives for each of the questions `texts`, whose vectors are `queries`. Outside a scope the dense lists
    of several are read by one statement, in one pass over the corpus's vectors."""
    dense = [at for at, query in enumerate(queries) if query is not None and mode != "lexical" and scope is None]
    lists = dict[int, dict[int, float]]()
    if len(dense) > 1:
        lists = {at: {} for at in dense}
        named = {"corpus": corpus, "queries": [str(queries[at]) for at in dense], "n": n}
        for row in conn.execute(DENSES, named):
            lists[dense[row["ordinal"] - 1]][row["chunk_id"]] = row["cosine"]
    return [
        find(conn, corpus, text, mode, query, profile, longest, n, k, scope, reach, lists.get(at))
        for at, (text, query) in enumerate(zip(texts, queries, strict=True))
    ]
