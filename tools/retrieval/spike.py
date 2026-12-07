"""The lexical spike (plan WP4.1; docs/reports/stage4-lexical-spike.md): PostgreSQL's built-in full-text rank against
the prototype's BM25 on the MuSiQue development questions.

    spike.py lexical <database url> <out.npz>  the workspace's interpreter: the passages into a table of their own,
                                               every development question's exact `ts_rank_cd` per normalisation, the
                                               chunks its query matches and the time of the top-n query
    spike.py compare <lexical.npz> <out.json>  the prototype's interpreter: the reference and its checks, the harness
                                               check and the grid; prints the JSON it writes

`IG_RETRIEVAL_DATA` is the saved MuSiQue set, checked against its `SHA256SUMS`; `IG_PROTOTYPE_DIR` the prototype.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import time
from collections.abc import Callable, Iterator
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
TABLE = "spike_passages"
QUERY = "(SELECT replace(strip(to_tsvector('simple', %(q)s))::text, ' ', ' | ')::tsquery)"  # the OR of its lexemes
SCORES = f"SELECT row, ts_rank_cd(tsv, q, %(r)s) FROM {TABLE}, {QUERY} AS x(q) WHERE tsv @@ q"
BEST = (
    f"SELECT row FROM {TABLE}, {QUERY} AS x(q) WHERE tsv @@ q ORDER BY ts_rank_cd(tsv, q, %(r)s) DESC, row LIMIT %(n)s"
)

Bridges = Callable[[np.ndarray], np.ndarray]  # seeds (rows, SEEDS) -> (rows, chunks) bool, the seeds included
Rank = Callable[[np.ndarray, np.ndarray, np.ndarray], np.ndarray]  # (base, seeds, bridged) -> the bridge's scores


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


def lexical(url: str, out: Path) -> int:
    import psycopg

    root = data()
    passages = list(jsonl(root / "passages.jsonl"))
    dev = [q for q in jsonl(root / "questions.jsonl") if q["split"] == "dev"]
    scores = np.zeros((len(NORMS), len(dev), len(passages)), dtype=np.float32)
    matched = np.zeros(len(dev), dtype=np.int64)
    seconds = np.zeros((len(NORMS), len(SIZES), len(dev)))
    with psycopg.connect(url, autocommit=True) as conn:
        index(conn, [text(p) for p in passages])
        version = conn.info.server_version
        for i, question in enumerate(dev):
            for k, r in enumerate(NORMS):
                found = conn.execute(SCORES, {"q": question["question"], "r": r}).fetchall()
                rows = np.array([row for row, _ in found], dtype=np.int64)
                scores[k, i, rows] = [score for _, score in found]
                matched[i] = len(rows)
                for s, n in enumerate(SIZES):
                    start = time.perf_counter()
                    conn.execute(BEST, {"q": question["question"], "r": r, "n": n}).fetchall()
                    seconds[k, s, i] = time.perf_counter() - start
            if i % 100 == 99:
                print(f"{i + 1} questions", flush=True)
    query_ids = np.array([q["query_id"] for q in dev])
    np.savez(out, scores=scores, matched=matched, seconds=seconds, query_ids=query_ids, version=np.array(version))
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
    bridges: Bridges,
    rank: Rank,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The service model's (hybrid, bridge, ranked) for rows of questions. The candidates are the lexical top `n` of
    the chunks a query matches (a score above 0) and the dense top `n`. The lexical score is divided by its top; a
    candidate outside the list keeps its exact score or takes 0 (`exact_h`), and a bridged chunk that is no candidate
    likewise (`exact_b`). `ranked` holds the chunks the bridge ranks; every other chunk scores -inf."""
    listed = held(best(lex, id_order, n), lex.shape) & (lex > 0)
    candidates = listed | held(best(dense, id_order, n), lex.shape)
    top = lex.max(axis=1, keepdims=True)
    unit = np.divide(lex, top, out=np.zeros(lex.shape), where=top > 0)
    inside = np.where(listed | (candidates & exact_h), unit, 0.0)
    hybrid = np.where(candidates, dense + HYBRID * inside, -np.inf)
    base = np.where(candidates, dense + BASE * inside, -np.inf)
    seeds = best(base, id_order, SEEDS)
    bridged = bridges(seeds)
    outside = np.where(listed | exact_b, unit, 0.0)
    base = np.where(candidates, base, np.where(bridged, dense + BASE * outside, -np.inf))
    return hybrid, rank(base, seeds, bridged), candidates | bridged


def choice(grid: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The report's rule: of the built-in configurations that pass, the best `bridge`; ties to zero before exact (b,
    then h), the smaller n, the lower normalisation."""
    passing = [g for g in grid if g["scorer"] != "bm25" and g["passes"]]
    order = lambda g: (g["bridge"], g["b"] == "zero", g["h"] == "zero", -g["n"], -int(g["scorer"][1:]))  # noqa: E731
    return max(passing, key=order) if passing else None


def compare(lexical_npz: Path, out: Path) -> int:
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
    results = root / "results"
    manifest, selection = (
        json.loads((results / f).read_text(encoding="utf-8")) for f in ("manifest.json", "selection.json")
    )
    labels = {"dense": "dense", "hybrid": selection["bm25_fusion"], "bridge": selection["bridge_anchors"]}
    assert labels["hybrid"] == f"grid:bm25_fusion:lam={HYBRID}"
    assert labels["bridge"] == f"grid:bridge_anchors:k={SEEDS},lam={LAM},lex={BASE}"
    ids = [p["passage_id"] for p in passages]
    id_order = np.argsort(np.argsort(ids))
    vectors = np.load(root / "embeddings" / f"{manifest['embedding_keys']['passages']}.npy")
    x = np.empty_like(vectors)
    x[np.argsort(ids)] = vectors  # embedded in passage-id order
    q = np.load(root / "embeddings" / f"{manifest['embedding_keys']['queries']}.npy")
    header, *rows = jsonl(root / "mentions.jsonl")
    forms = mentions.anchor_forms({row["id"]: row["mentions"] for row in rows}, ids)
    texts = [text(p) for p in passages]
    lexicon = bm25.BM25(texts, K1, B)
    names = graph.EntityGraph.names(texts, forms, BRIDGE_DEGREE)
    asked = names.asked([question["question"] for question in questions])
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
    dev = np.flatnonzero([question["split"] == "dev" for question in questions])
    test = np.flatnonzero([question["split"] == "test" for question in questions])
    assert [questions[i]["query_id"] for i in dev] == query_ids.tolist()

    def recall(scores: np.ndarray, at: np.ndarray) -> np.ndarray:
        ranks = (suite.gold_ranks(s, gold[i], id_order)[0] for s, i in zip(scores, at, strict=True))
        return np.array([suite.evidence(r, [TOP])[f"recall@{TOP}"] for r in ranks])

    scorers: dict[str, int | None] = {"bm25": None, **{f"r{r}": k for k, r in enumerate(NORMS)}}
    grid = [
        (name, n, h, b)
        for name in scorers
        for n in (*SIZES, *((len(ids),) if name == "bm25" else ()))
        for h in (False, True)
        for b in (False, True)
    ]
    reference = {method: np.zeros(len(questions)) for method in labels}
    differing = dict.fromkeys(labels, 0)
    measured = {key: np.zeros((2, len(dev))) for key in grid}
    unranked = dict.fromkeys(grid, 0)
    harness_equal = every_bm25 = 0
    for start in range(0, len(questions), BLOCK):
        at = np.arange(start, min(start + BLOCK, len(questions)))
        st = SimpleNamespace(
            dense=q[at] @ x.T,
            bm25=np.stack([lexicon.scores(questions[i]["question"]) for i in at]),
            passages=x,
            id_order=id_order,
            names=names,
            asked=[asked[i] for i in at],
            query=q[at],
        )
        locked = scoring.Method("bridge_anchors", "grid", labels["bridge"], k=SEEDS, lam=LAM, lex=BASE)
        scores = {
            "dense": st.dense,
            "hybrid": scoring.bm25_fusion(st, HYBRID),
            "bridge": scoring.bridge_scores(locked, st),
        }
        for method, s in scores.items():
            reference[method][at] = recall(s, at)
            for qi, top10 in zip(at, best(s, id_order, 10), strict=True):
                differing[method] += saved[(labels[method], questions[qi]["query_id"])] != [ids[j] for j in top10]
        local = np.flatnonzero(np.isin(at, dev))
        if not len(local):
            continue
        rows_dev = np.searchsorted(dev, at[local])
        every_bm25 += int((st.bm25[local] > 0).all(axis=1).sum())
        dense, vector, chosen = st.dense[local], st.query[local], [st.asked[j] for j in local]
        reference_top = best(scores["bridge"][local], id_order, TOP)
        for key in grid:
            name, n, h, b = key
            k = scorers[name]
            lex = st.bm25[local] if k is None else built_in[k][rows_dev]
            hybrid, bridge, ranked = service(
                dense,
                lex,
                id_order,
                n,
                h,
                b,
                partial(names.bridges, asked=chosen),
                partial(query.residual_ranking, x, query=vector, lam=LAM),
            )
            measured[key][0, rows_dev] = recall(hybrid, at[local])
            measured[key][1, rows_dev] = recall(bridge, at[local])
            unranked[key] += int((~np.take_along_axis(ranked, reference_top, axis=1)).any(axis=1).sum())
            if key == ("bm25", len(ids), True, True):
                same = (hybrid == scores["hybrid"][local]).all(axis=1) & (bridge == scores["bridge"][local]).all(axis=1)
                harness_equal += int(same.sum())
        print(f"{at[-1] + 1} questions", flush=True)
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
        grid_rows[-1]["passes"] = (
            grid_rows[-1]["bridge_vs_reference"]["ci_high"] >= 0 and grid_rows[-1]["bridge"] > grid_rows[-1]["hybrid"]
        )
    degrees = np.asarray(names.incidence.sum(axis=0)).ravel().astype(int)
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
            f"r{r},n{n}": {p: round(float(np.percentile(seconds[k, s], p)) * 1000, 1) for p in (50, 95, 100)}
            for k, r in enumerate(NORMS)
            for s, n in enumerate(SIZES)
        },
        "names": {
            "bridging": int(names.incidence.shape[1]),
            "links": int(names.incidence.nnz),
            "largest_degrees": sorted(degrees.tolist(), reverse=True)[:10],
            "questions_naming_one": int(sum(len(a) > 0 for a in asked)),
        },
        "postgres": str(version),
        "mentions_header": header,
    }
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0


def main() -> int:
    command, *args = sys.argv[1:]
    if command == "lexical":
        return lexical(args[0], Path(args[1]))
    if command == "compare":
        return compare(Path(args[0]), Path(args[1]))
    sys.exit(f"unknown command {command!r}")


if __name__ == "__main__":
    sys.exit(main())
