"""The lexical spike (plan WP4.1; docs/reports/stage4-lexical-spike.md): PostgreSQL's built-in full-text rank against
the prototype's BM25 on the MuSiQue development questions.

    spike.py lexical <database url> <out.npz>  the workspace's interpreter: the passages into a table of their own,
                                               every development question's exact `ts_rank_cd` per normalisation, the
                                               chunks its query matches and the time of the top-n query
    spike.py sql <database url> <corpus> <out.npz>
                                               the workspace's interpreter: the same from `lexical_search_v1`, the BM25
                                               of WP4.4, on a gate corpus that the stack has built (tools/retrieval)
    spike.py compare <lexical.npz> <out.json>  the prototype's interpreter: the reference and its checks, the harness
                                               check and the grid of the file's scorers; prints the JSON it writes

`IG_RETRIEVAL_DATA` is the saved MuSiQue set, checked against its `SHA256SUMS`; `IG_PROTOTYPE_DIR` the prototype.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

NORMS = (0, 1, 2)  # ts_rank_cd normalisation: none, 1 + log(length), length
SIZES = (100, 200, 500)  # the candidate lists
HYBRID, BASE, LAM, SEEDS = 0.3, 0.1, 0.2, 2  # the reference's locked rows
K1, B, BRIDGE_DEGREE = 1.5, 0.75, 100
SEED, TOP, BLOCK = 42, 5, 100  # bootstrap seed; recall cut; questions per block
WORKERS, TIMED = 12, 100  # connections that rank in parallel; questions timed alone, one query at a time
TABLE = "spike_passages"
QUERY = "(SELECT replace(strip(to_tsvector('simple', %(q)s))::text, ' ', ' | ')::tsquery)"  # the OR of its lexemes
RANKS = ", ".join(f"ts_rank_cd(tsv, q, {r})" for r in NORMS)
SCORES = f"SELECT row, {RANKS} FROM {TABLE}, {QUERY} AS x(q) WHERE tsv @@ q"  # every match, each normalisation
BEST = (
    f"SELECT row FROM {TABLE}, {QUERY} AS x(q) WHERE tsv @@ q ORDER BY ts_rank_cd(tsv, q, %(r)s) DESC, row LIMIT %(n)s"
)
SEARCH = "SELECT chunk_id, score FROM ingestion_api.lexical_search_v1(%s, %s, %s)"
CHUNKS = (  # a gate corpus's current chunks, the passage each holds (its document's external id) and its text's hash
    "SELECT c.chunk_id, d.external_id, c.text_hash FROM ingestion_api.chunks_v1 c JOIN ingestion_api.documents_v1 d"
    " USING (document_id) WHERE c.corpus_id = %s AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL"
)


def data() -> Path:
    root = Path(os.environ["IG_RETRIEVAL_DATA"])
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, name = line.split(" *", 1)
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
            sys.exit(f"{name}: SHA-256 differs from the saved set")
    return root


def jsonl(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding="utf-8") as lines:
        yield from (json.loads(line) for line in lines if line.strip())


def text(passage: dict[str, Any]) -> str:
    return f"{passage['title']}\n{passage['text']}"  # what the prototype's BM25 and embedder read


def index(conn: Any, texts: list[str]) -> None:
    """`texts` into the table, each row numbered by its position, with the lexical column and its GIN index."""
    conn.execute(f"DROP TABLE IF EXISTS {TABLE}")
    conn.execute(
        f"CREATE TABLE {TABLE} (row int PRIMARY KEY, body text NOT NULL, "
        "tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', body)) STORED)"
    )
    with conn.cursor().copy(f"COPY {TABLE} (row, body) FROM STDIN") as copy:
        for row, body in enumerate(texts):
            copy.write_row((row, body))
    conn.execute(f"CREATE INDEX ON {TABLE} USING gin (tsv)")
    conn.execute(f"ANALYZE {TABLE}")


def ranks(url: str, questions: list[str], scores: np.ndarray, matched: np.ndarray, part: np.ndarray) -> None:
    """Fill `scores` (normalisation, question, chunk) and `matched` for the questions numbered `part`, on a connection
    of their own."""
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        for i in part:
            found = conn.execute(SCORES, {"q": questions[i]}).fetchall()
            rows = np.array([row[0] for row in found], dtype=np.int64)
            for k in range(len(NORMS)):
                scores[k, i, rows] = [row[k + 1] for row in found]
            matched[i] = len(rows)


def lexical(url: str, out: Path) -> int:
    import psycopg

    root = data()
    passages = list(jsonl(root / "passages.jsonl"))
    dev = [q for q in jsonl(root / "questions.jsonl") if q["split"] == "dev"]
    questions = [q["question"] for q in dev]
    scores = np.zeros((len(NORMS), len(dev), len(passages)), dtype=np.float32)
    matched = np.zeros(len(dev), dtype=np.int64)
    seconds = np.zeros((len(NORMS), len(SIZES), TIMED))
    with psycopg.connect(url, autocommit=True) as conn:
        index(conn, [text(p) for p in passages])
        version = conn.info.server_version
    with ThreadPoolExecutor(WORKERS) as pool:
        fill = partial(ranks, url, questions, scores, matched)
        list(pool.map(fill, np.array_split(np.arange(len(dev)), WORKERS)))
    print("ranked", flush=True)
    # Nothing else runs: the time of one search. Every 16th question, so every question type; no prepared statement,
    # whose generic plan cannot read the question's words, so each query is planned for its own.
    with psycopg.connect(url, autocommit=True, prepare_threshold=None) as conn:
        for i, question in enumerate(questions[:: len(dev) // TIMED][:TIMED]):
            for k, r in enumerate(NORMS):
                for s, n in enumerate(SIZES):
                    start = time.perf_counter()
                    conn.execute(BEST, {"q": question, "r": r, "n": n}).fetchall()
                    seconds[k, s, i] = time.perf_counter() - start
    query_ids = np.array([q["query_id"] for q in dev])
    np.savez(out, scores=scores, matched=matched, seconds=seconds, query_ids=query_ids, version=np.array(version))
    return 0


def searched(
    url: str, corpus: str, rows: np.ndarray, questions: list[str], scores: np.ndarray, part: np.ndarray
) -> None:
    """Fill `scores` (question, passage row) with every match of the questions numbered `part`."""
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        for i in part:
            found: np.ndarray = np.array(conn.execute(SEARCH, (corpus, questions[i], rows.size)).fetchall()).reshape(
                -1, 2
            )
            scores[i, rows[found[:, 0].astype(np.int64)]] = found[:, 1]


def sql(url: str, corpus: str, out: Path) -> int:
    import psycopg

    root = data()
    passages = list(jsonl(root / "passages.jsonl"))
    dev = [q for q in jsonl(root / "questions.jsonl") if q["split"] == "dev"]
    questions = [q["question"] for q in dev]
    with psycopg.connect(url, autocommit=True) as conn:
        held_by = conn.execute(CHUNKS, (corpus,)).fetchall()
        version = conn.info.server_version
    expected = {p["passage_id"]: hashlib.sha256(text(p).encode()).hexdigest() for p in passages}
    if sorted((passage, digest) for _, passage, digest in held_by) != sorted(expected.items()):
        sys.exit(f"{corpus}: its current chunks are not the passages' texts, one per passage")
    row_of = {p["passage_id"]: row for row, p in enumerate(passages)}
    rows = np.full(max(chunk for chunk, _, _ in held_by) + 1, -1)
    for chunk, passage, _ in held_by:
        rows[chunk] = row_of[passage]
    scores = np.zeros((len(dev), len(passages)))  # BM25 in double precision, as the function returns it
    with ThreadPoolExecutor(WORKERS) as pool:
        list(
            pool.map(
                partial(searched, url, corpus, rows, questions, scores), np.array_split(np.arange(len(dev)), WORKERS)
            )
        )
    print("searched", flush=True)
    seconds = np.zeros((1, len(SIZES), TIMED))
    with psycopg.connect(url, autocommit=True) as conn:  # as `lexical` times its query
        for i, question in enumerate(questions[:: len(dev) // TIMED][:TIMED]):
            for s, n in enumerate(SIZES):
                start = time.perf_counter()
                conn.execute(SEARCH, (corpus, question, n)).fetchall()
                seconds[0, s, i] = time.perf_counter() - start
    np.savez(
        out,
        scores=scores[None],
        matched=(scores > 0).sum(axis=1),
        seconds=seconds,
        query_ids=np.array([q["query_id"] for q in dev]),
        version=np.array(version),
        names=np.array(["sql"]),
    )
    return 0


def best(scores: np.ndarray, id_order: np.ndarray, k: int) -> np.ndarray:
    """(rows, k): each row's k best chunks, best first, ties in passage order (the prototype's `order`)."""
    return np.stack([np.lexsort((id_order, -row))[:k] for row in scores])


def held(indices: np.ndarray, shape: tuple[int, ...]) -> np.ndarray:
    out = np.zeros(shape, dtype=bool)
    np.put_along_axis(out, indices, True, axis=1)
    return out


def service(
    dense: np.ndarray,
    lex: np.ndarray,
    id_order: np.ndarray,
    n: int,
    exact_h: bool,
    exact_b: bool,
    bridges: Callable[[np.ndarray], np.ndarray],  # seeds (rows, SEEDS) -> (rows, chunks), the seeds included
    rank: Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray],  # (base, seeds, bridged) -> scores
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The service model's (hybrid, bridge, ranked) for rows of questions. The candidates are the lexical top `n` of
    the chunks a query matches (a score above 0) and the dense top `n`. The lexical score is divided by its top; a
    candidate outside the list keeps its exact score or takes 0 (`exact_h`), and a bridged chunk that is no candidate
    likewise (`exact_b`). `ranked` holds the chunks the bridge ranks; every other chunk scores -inf."""
    listed = held(best(lex, id_order, n), lex.shape) & (lex > 0)
    candidates = listed | held(best(dense, id_order, n), lex.shape)
    top = lex.max(axis=1, keepdims=True)
    unit = np.divide(lex, top, out=np.zeros(lex.shape), where=top > 0)
    inside = np.where(listed | exact_h, unit, 0.0)  # read on the candidates only
    hybrid = np.where(candidates, dense + HYBRID * inside, -np.inf)
    base = np.where(candidates, dense + BASE * inside, -np.inf)
    seeds = best(base, id_order, SEEDS)
    bridged = bridges(seeds)
    outside = unit if exact_b else 0.0  # read on bridged chunks that are no candidates
    base = np.where(candidates, base, np.where(bridged, dense + BASE * outside, -np.inf))
    return hybrid, rank(base, seeds, bridged), candidates | bridged


def passes(point: dict[str, Any]) -> bool:
    """The owner's rule: the interval of (service - reference) `bridge` is not wholly below zero, and the service's
    `bridge` is above its `hybrid`."""
    return bool(point["bridge_vs_reference"]["ci_high"] >= 0 and point["bridge"] > point["hybrid"])


def choice(grid: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The report's rule: of the service's configurations that pass, the best `bridge`; ties to zero before exact (b,
    then h), the smaller n, the lower normalisation."""
    passing = [g for g in grid if g["scorer"] != "bm25" and g["passes"]]
    if not passing:
        return None
    return min(passing, key=lambda g: (-g["bridge"], g["b"] != "zero", g["h"] != "zero", g["n"], g["scorer"]))


def prototype() -> SimpleNamespace:
    """The saved set as the prototype's own modules read it (its interpreter): the passages and questions, their
    vectors with the passages' in passage-id order, the BM25 index, and the name layer with each question's names."""
    root = data()
    sys.path[:0] = [os.environ["IG_PROTOTYPE_DIR"], str(Path(os.environ["IG_PROTOTYPE_DIR"]) / "eval_multihop")]
    bm25, metrics, scoring, graph, mentions, query, suite = (
        importlib.import_module(m)
        for m in (
            "evalkit.bm25",
            "evalkit.metrics",
            "evalkit.scoring",
            "v4_entity_bridges.graph",
            "v4_entity_bridges.mentions",
            "v4_entity_bridges.query",
            "multihop.metrics",
        )
    )
    passages, questions = list(jsonl(root / "passages.jsonl")), list(jsonl(root / "questions.jsonl"))
    manifest = json.loads((root / "results" / "manifest.json").read_text(encoding="utf-8"))
    ids = [p["passage_id"] for p in passages]
    vectors = np.load(root / "embeddings" / f"{manifest['embedding_keys']['passages']}.npy")
    x = np.empty_like(vectors)
    x[np.argsort(ids)] = vectors  # embedded in passage-id order
    _, *rows = jsonl(root / "mentions.jsonl")  # a header, then a row per passage
    forms = mentions.anchor_forms({row["id"]: row["mentions"] for row in rows}, ids)
    texts = [text(p) for p in passages]
    projected = mentions.projected_forms(texts, forms)
    names = graph.EntityGraph.build(projected, len(texts), BRIDGE_DEGREE, 0)  # `EntityGraph.names`, its projection kept
    q = np.load(root / "embeddings" / f"{manifest['embedding_keys']['queries']}.npy")
    return SimpleNamespace(
        root=root, metrics=metrics, scoring=scoring, query=query, suite=suite, questions=questions, ids=ids,
        id_order=np.argsort(np.argsort(ids)), x=x, q=q, lexicon=bm25.BM25(texts, K1, B), projected=projected,
        names=names, asked=names.asked([question["question"] for question in questions]),
    )  # fmt: skip


def compare(lexical_npz: Path, out: Path) -> int:
    p = prototype()
    metrics, scoring, query, suite, questions, ids = p.metrics, p.scoring, p.query, p.suite, p.questions, p.ids
    id_order, x, q, lexicon, projected, names, asked = p.id_order, p.x, p.q, p.lexicon, p.projected, p.names, p.asked
    results = p.root / "results"
    selection = json.loads((results / "selection.json").read_text(encoding="utf-8"))
    labels = {"dense": "dense", "hybrid": selection["bm25_fusion"], "bridge": selection["bridge_anchors"]}
    assert labels["hybrid"] == f"grid:bm25_fusion:lam={HYBRID}"
    assert labels["bridge"] == f"grid:bridge_anchors:k={SEEDS},lam={LAM},lex={BASE}"
    position = {pid: i for i, pid in enumerate(ids)}
    gold = np.zeros((len(questions), len(ids)), dtype=bool)
    for i, question in enumerate(questions):
        gold[i, [position[g] for g in question["gold_ids"]]] = True
    saved = {
        (r["label"], r["query_id"]): r["top10_ids"]
        for r in jsonl(results / "rows.jsonl")
        if r["n_candidates"] == len(ids) and r["label"] in labels.values()
    }
    with np.load(lexical_npz) as f:
        built_in, matched, seconds, query_ids, version = (
            f[k] for k in ("scores", "matched", "seconds", "query_ids", "version")
        )
        names_in = f["names"] if "names" in f else np.array([f"r{r}" for r in NORMS])  # `lexical` writes none
    dev = np.flatnonzero([question["split"] == "dev" for question in questions])
    test = np.flatnonzero([question["split"] == "test" for question in questions])
    assert [questions[i]["query_id"] for i in dev] == query_ids.tolist()

    def recall(scores: np.ndarray, at: np.ndarray) -> np.ndarray:
        golds = (suite.gold_ranks(s, gold[i], id_order)[0] for s, i in zip(scores, at, strict=True))
        return np.array([suite.evidence(g, [TOP])[f"recall@{TOP}"] for g in golds])

    scorers: dict[str, int | None] = {"bm25": None, **{str(name): k for k, name in enumerate(names_in)}}
    grid = [(name, n, h, b) for name in scorers for n in SIZES for h in (False, True) for b in (False, True)]
    grid.append(HARNESS := ("bm25", len(ids), True, True))  # every passage a candidate: the reference itself
    reference = {method: np.zeros(len(questions)) for method in labels}
    differing = dict.fromkeys(labels, 0)
    measured = {key: np.zeros((2, len(dev))) for key in grid}
    unranked = dict.fromkeys(grid, 0)
    harness_equal = every_bm25 = 0
    locked = scoring.Method("bridge_anchors", "grid", labels["bridge"], k=SEEDS, lam=LAM, lex=BASE)
    for split, members in (("dev", dev), ("test", test)):
        cosines = q[members] @ x.T  # a split's questions in one product, as the prototype multiplies them
        for start in range(0, len(members), BLOCK):
            at = members[start : start + BLOCK]
            st = SimpleNamespace(
                dense=cosines[start : start + BLOCK],
                bm25=np.stack([lexicon.scores(questions[i]["question"]) for i in at]),
                passages=x,
                id_order=id_order,
                names=names,
                asked=[asked[i] for i in at],
                query=q[at],
            )
            scores = {
                "dense": st.dense,
                "hybrid": scoring.bm25_fusion(st, HYBRID),
                "bridge": scoring.bridge_scores(locked, st),
            }
            for method, s in scores.items():
                reference[method][at] = recall(s, at)
                for qi, top10 in zip(at, best(s, id_order, 10), strict=True):
                    differing[method] += saved[(labels[method], questions[qi]["query_id"])] != [ids[j] for j in top10]
            print(f"{split}: {start + len(at)} questions", flush=True)
            if split == "test":
                continue
            rows_dev = np.arange(start, start + len(at))
            every_bm25 += int((st.bm25 > 0).all(axis=1).sum())
            reference_top = best(scores["bridge"], id_order, TOP)
            for key in grid:
                name, n, h, b = key
                k = scorers[name]
                hybrid, bridge, ranked = service(
                    st.dense,
                    st.bm25 if k is None else built_in[k][rows_dev],
                    id_order,
                    n,
                    h,
                    b,
                    partial(names.bridges, asked=st.asked),
                    partial(query.residual_ranking, x, query=st.query, lam=LAM),
                )
                measured[key][0, rows_dev] = recall(hybrid, at)
                measured[key][1, rows_dev] = recall(bridge, at)
                unranked[key] += int((~np.take_along_axis(ranked, reference_top, axis=1)).any(axis=1).sum())
                if key == HARNESS:
                    same = (hybrid == scores["hybrid"]).all(axis=1) & (bridge == scores["bridge"]).all(axis=1)
                    harness_equal += int(same.sum())
    grid_rows = []
    for key in grid:
        name, n, h, b = key
        hybrid_recall, bridge_recall = measured[key]
        grid_rows.append({
            "scorer": name, "n": n, "h": "exact" if h else "zero", "b": "exact" if b else "zero",
            "hybrid": float(hybrid_recall.mean()), "bridge": float(bridge_recall.mean()),
            "bridge_vs_reference": metrics.paired_bootstrap(bridge_recall, reference["bridge"][dev], SEED),
            "hybrid_vs_reference": metrics.paired_bootstrap(hybrid_recall, reference["hybrid"][dev], SEED),
            "reference_top_unranked": unranked[key],
        })  # fmt: skip
        grid_rows[-1]["passes"] = passes(grid_rows[-1])
    degrees = Counter(form for names_of in projected for form in names_of)
    report: dict[str, Any] = {
        "reference": {
            s: {m: float(r[at].mean()) for m, r in reference.items()} for s, at in (("test", test), ("dev", dev))
        },
        "rows_differing": differing,
        "harness_equal_questions": harness_equal,
        "every_passage_matches": {"bm25": every_bm25, "built_in": int((matched == len(ids)).sum())},
        "grid": grid_rows,
        "choice": choice(grid_rows),
        "matched": {p: float(np.percentile(matched, p)) for p in (50, 95, 100)},
        "milliseconds": {
            f"{name},n{n}": {p: round(float(np.percentile(seconds[k, s], p)) * 1000, 1) for p in (50, 95, 100)}
            for k, name in enumerate(names_in)
            for s, n in enumerate(SIZES)
        },
        "names": {
            **names.counts,
            "projected": sum(map(len, projected)),  # (chunk, name) pairs of every name, bridging or not
            "largest_degrees": sorted(degrees.values(), reverse=True)[:10],
            "dev_questions_naming_one": int(sum(len(asked[i]) > 0 for i in dev)),
        },
        "postgres": str(version),
    }
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0


def main() -> int:
    command, *args = sys.argv[1:]
    if command == "lexical":
        return lexical(args[0], Path(args[1]))
    if command == "sql":
        return sql(args[0], args[1], Path(args[2]))
    if command == "compare":
        return compare(Path(args[0]), Path(args[1]))
    sys.exit(f"unknown command {command!r}")


if __name__ == "__main__":
    sys.exit(main())
