"""The retrieval gate (plan WP4.9; 07 §10; docs/reports/m2-prototype-parity.md): the service's search on the gate
corpus against the prototype's recorded results, on the MuSiQue questions.

    harness.py bridges <out.json>       the prototype's interpreter: per question, the reference's two seeds and the
                                        passages its bridge step reaches from them (layer (a))
    harness.py sets <database url> <corpus> <bridges.json> <out.json>
                                        the service's bridge statement from the same seeds, as role
                                        `navigation_reader`: the chunks it reaches against the reference's, per
                                        question (layer (a))
    harness.py replay <out.json>        the stub's file of recorded question vectors (deploy/compose/gate.yaml), each
                                        under the text the gateway sends: the gate profile's query prefix, the question
    harness.py run <split> <corpus> <out.json>
                                        through the proxy (`IG_API_URL`, `IG_API_TOKEN`): every question of the split
                                        in `hybrid` and `bridge`, recall@5 against the prototype's per-question rows,
                                        their paired bootstrap and the owner's rule; then, on every 16th question one
                                        at a time, the time of each mode and of the one- and two-hop subgraph of the
                                        bridge's seeds (layer (b))
    harness.py vectors <server url> <out.json>
                                        an embeddings server's vectors of every recorded question
                                        (`ig_llm_gateway.embedder`, 08 §9), asked as the gateway asks, against the
                                        recorded ones: a mean cosine of at least 0.999 agrees; where the server
                                        is on an internal network, from a container on that network

`IG_RETRIEVAL_DATA` is the saved MuSiQue set, checked against its `SHA256SUMS`; `IG_PROTOTYPE_DIR` the prototype.
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import spike
from spike import BASE, LAM, SEED, SEEDS, TOP, jsonl

MODES = ("hybrid", "bridge")
RESAMPLES, MARGIN, LIVE = 1000, 0.02, 0.999  # the prototype's bootstrap; its parity margin; the live vectors' cosine
WORKERS, EVERY = 4, 16  # requests in flight; one question in EVERY timed alone
BATCH = 64  # texts per request of `vectors`, the Qwen3 route's `max_batch`
PROFILES = json.loads(Path(__file__).with_name("profiles.json").read_text(encoding="utf-8"))  # the gate corpus's
EMBEDDING = next(p["config"] for p in PROFILES if p["kind"] == "embedding")


def bridges(out: Path) -> int:
    p = spike.prototype()
    locked = p.scoring.Method("bridge_anchors", "grid", "", k=SEEDS, lam=LAM, lex=BASE)
    cases = []
    for split in ("dev", "test"):
        members = np.flatnonzero([question["split"] == split for question in p.questions])
        cosines = p.q[members] @ p.x.T  # a split's questions in one product, as the prototype multiplies them
        for start in range(0, len(members), spike.BLOCK):
            at = members[start : start + spike.BLOCK]
            st = SimpleNamespace(
                dense=cosines[start : start + spike.BLOCK],
                bm25=np.stack([p.lexicon.scores(p.questions[i]["question"]) for i in at]),
                id_order=p.id_order,
                names=p.names,
                asked=[p.asked[i] for i in at],
            )
            _, top = p.scoring.fused_seeds(locked, st)
            reached = p.scoring.bridge_candidates(st, top, p.scoring.BRIDGE["bridge_anchors"])
            for row, i in enumerate(at):
                seeds, bridged = [p.ids[j] for j in top[row]], [p.ids[j] for j in np.flatnonzero(reached[row])]
                cases.append({"query_id": p.questions[i]["query_id"], "seeds": seeds, "bridged": bridged})
    out.write_text(json.dumps(cases), encoding="utf-8")
    print(f"{len(cases)} questions; {sum(len(c['bridged']) for c in cases)} passages reached")
    return 0


def recorded() -> SimpleNamespace:
    """The saved set: its folder, its questions with their recorded vectors in one order, and each passage's recorded
    vector by its id (the passages were embedded in passage-id order)."""
    root = spike.data()
    keys = json.loads((root / "results" / "manifest.json").read_text(encoding="utf-8"))["embedding_keys"]
    x, q = (np.load(root / "embeddings" / f"{keys[kind]}.npy") for kind in ("passages", "queries"))
    ids = sorted(p["passage_id"] for p in jsonl(root / "passages.jsonl"))
    return SimpleNamespace(
        root=root, questions=list(jsonl(root / "questions.jsonl")), q=q, x=dict(zip(ids, x, strict=True))
    )


def sets(url: str, corpus: str, cases_json: Path, out: Path) -> int:
    import psycopg
    from ig_common.forms import word_grams
    from ig_navigation import search
    from psycopg.rows import dict_row

    r = recorded()
    questions, q = r.questions, r.q
    row = {question["query_id"]: i for i, question in enumerate(questions)}
    differing = []
    cases = json.loads(cases_json.read_text(encoding="utf-8"))
    with psycopg.connect(url, row_factory=dict_row) as conn:
        conn.execute("SET ROLE navigation_reader")  # as the API reads
        chunk = {c["external_id"]: c["chunk_id"] for c in conn.execute(spike.CHUNKS, (corpus,))}
        passage = {number: pid for pid, number in chunk.items()}
        bound = {b["kind"]: b for b in conn.execute(search.PROFILES, {"corpus": corpus})}
        longest = bound["resolution"]["config"]["max_form_words"]
        named = {"corpus": corpus, "profile": bound["embedding"]["profile_id"], "probes": []}
        for case in cases:
            i = row[case["query_id"]]
            asked = {
                "grams": sorted(word_grams(questions[i]["question"], longest)),
                "query": str(q[i].tolist()),
                "seeds": [chunk[seed] for seed in case["seeds"]],
            }
            reached = {passage[b["chunk_id"]] for b in conn.execute(search.BRIDGE, named | asked)} | set(case["seeds"])
            if reached != set(case["bridged"]):
                missing, extra = set(case["bridged"]) - reached, reached - set(case["bridged"])
                differing.append({"query_id": case["query_id"], "missing": sorted(missing), "extra": sorted(extra)})
    report = {"questions": len(cases), "equal": len(cases) - len(differing), "differing": differing}
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report | {"differing": differing[:5]}, indent=1))
    return 0 if not differing else 1


def replay(out: Path) -> int:
    r = recorded()
    texts = [EMBEDDING["query_prefix"] + question["question"] for question in r.questions]
    out.write_text(
        json.dumps({"model": EMBEDDING["expected_model"], "vectors": dict(zip(texts, r.q.tolist(), strict=True))}),
        encoding="utf-8",
    )
    return 0


def recall(top: list[str], gold: list[str]) -> float:
    return len(set(top[:TOP]) & set(gold)) / len(gold)


def paired(a: np.ndarray, b: np.ndarray) -> dict[str, float]:
    """The prototype's paired bootstrap (`evalkit.metrics.paired_bootstrap`): the mean of a - b, with a percentile 95 %
    interval over `RESAMPLES` resamples of the questions, seeded with `SEED`."""
    diff = a - b
    means = diff[np.random.default_rng(SEED).integers(0, len(diff), size=(RESAMPLES, len(diff)))].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return {"delta": float(diff.mean()), "ci_low": float(low), "ci_high": float(high)}


def milliseconds(seconds: list[float]) -> dict[str, float]:
    return {f"p{p}": round(float(np.percentile(seconds, p)) * 1000, 1) for p in (50, 95)}


def run(split: str, corpus: str, out: Path) -> int:
    import httpx

    r = recorded()
    asked = [(i, question) for i, question in enumerate(r.questions) if question["split"] == split]
    selection = json.loads((r.root / "results" / "selection.json").read_text(encoding="utf-8"))
    labels = {"hybrid": selection["bm25_fusion"], "bridge": selection["bridge_anchors"]}
    in_process = {  # the prototype's recall@5 per question, every passage a candidate
        (row["label"], row["query_id"]): row["recall@5"]
        for row in jsonl(r.root / "results" / "rows.jsonl")
        if row["n_candidates"] == len(r.x) and row["label"] in labels.values()
    }
    token = os.environ.get("IG_API_TOKEN", "dev-reader")
    api = httpx.Client(
        base_url=f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1/corpora/{corpus}",
        headers={"Authorization": f"Bearer {token}"},
        timeout=60,
    )

    def search(text: str, mode: str) -> list[dict[str, Any]]:
        answer = api.post("/search", json={"query": text, "mode": mode, "k": TOP, "explain": True})
        answer.raise_for_status()
        assert answer.json()["mode_used"] == mode, (mode, text)  # never a lexical fallback
        return list(answer.json()["results"])

    pairs = [(i, question["question"], mode) for i, question in asked for mode in MODES]
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = pool.map(lambda pair: search(*pair[1:]), pairs)
        found = {(i, mode): hits for (i, _, mode), hits in zip(pairs, answers, strict=True)}
        chunks = sorted({hit["chunk_id"] for hits in found.values() for hit in hits})
        documents = pool.map(lambda chunk: api.get(f"/chunks/{chunk}").raise_for_status().json()["document"], chunks)
        passage = {chunk: document["external_id"] for chunk, document in zip(chunks, documents, strict=True)}
    dense = max(  # the dense part against the recorded vectors: equal when the stub replays them
        abs(hit["scores"]["dense"] - float(r.q[i] @ r.x[passage[hit["chunk_id"]]]))
        for (i, _), hits in found.items()
        for hit in hits
    )
    measured: dict[str, Any] = {}
    differences: dict[str, list[dict[str, Any]]] = {}
    for mode in MODES:
        service = np.array(
            [recall([passage[h["chunk_id"]] for h in found[(i, mode)]], qq["gold_ids"]) for i, qq in asked]
        )
        reference = np.array([in_process[(labels[mode], qq["query_id"])] for _, qq in asked])
        measured[mode] = {"service": service.mean(), "in_process": reference.mean(), **paired(service, reference)}
        differences[mode] = [
            {"query_id": qq["query_id"], "service": s, "in_process": r}
            for (_, qq), s, r in zip(asked, service, reference, strict=True)
            if s != r
        ]
    hybrid, bridge = measured["hybrid"], measured["bridge"]
    point = {"bridge_vs_reference": bridge, "bridge": bridge["service"], "hybrid": hybrid["service"]}
    timed: dict[str, list[float]] = {mode: [] for mode in ("lexical", *MODES, "one hop", "two hops")}
    for _, question in asked[::EVERY]:
        for mode in ("lexical", *MODES):
            start = time.perf_counter()
            hits = search(question["question"], mode)
            timed[mode].append(time.perf_counter() - start)
        seeds = [f"chunk:{h['chunk_id']}" for h in hits if h["role"] == "seed"]
        for hops, name in ((1, "one hop"), (2, "two hops")):
            start = time.perf_counter()
            api.get("/subgraph", params={"seeds": seeds, "hops": hops}).raise_for_status()
            timed[name].append(time.perf_counter() - start)
    report = {
        "split": split,
        "questions": len(asked),
        **measured,
        "passes": spike.passes(point),  # the owner's rule
        "bridge_minus_in_process_hybrid": bridge["service"] - hybrid["in_process"],
        "within_margin": abs(bridge["delta"]) <= MARGIN,
        "dense_max_difference": dense,
        "milliseconds": {name: milliseconds(seconds) for name, seconds in timed.items()},
        "timed_questions": len(timed["lexical"]),
        "differences": differences,
    }
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "differences"}, indent=1))
    return 0 if report["passes"] else 1


def vectors(server: str, out: Path) -> int:
    import httpx

    r = recorded()
    texts = [EMBEDDING["query_prefix"] + question["question"] for question in r.questions]
    live: list[list[float]] = []
    with httpx.Client(base_url=server, timeout=120) as client:
        for start in range(0, len(texts), BATCH):
            body = {"model": EMBEDDING["expected_model"], "input": texts[start : start + BATCH]}
            answer = client.post("/v1/embeddings", json=body)
            answer.raise_for_status()
            live += [item["embedding"] for item in answer.json()["data"]]
    cosines = np.sum(r.q * np.array(live), axis=1)  # both of unit length
    report = {
        "questions": len(texts),
        "mean_cosine": float(cosines.mean()),
        "min_cosine": float(cosines.min()),
        "agree": bool(cosines.mean() >= LIVE),
    }
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))
    return 0 if report["agree"] else 1


def main() -> int:
    command, *args = sys.argv[1:]
    if command == "bridges":
        return bridges(Path(args[0]))
    if command == "sets":
        return sets(args[0], args[1], Path(args[2]), Path(args[3]))
    if command == "replay":
        return replay(Path(args[0]))
    if command == "run":
        return run(args[0], args[1], Path(args[2]))
    if command == "vectors":
        return vectors(args[0], Path(args[1]))
    sys.exit(f"unknown command {command!r}")


if __name__ == "__main__":
    sys.exit(main())
