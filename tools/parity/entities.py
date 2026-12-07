"""Structural and name parity: the prototype's entity layer on the reference corpus (plan WP3.1; 03 §10, 04 §10).

    entities.py           prototype's interpreter: the journal's chunk texts and mention cache (IG_REFERENCE_JOURNAL)
                          and the prototype's own entity code (IG_PROTOTYPE_DIR) -> two text-free files in
                          `fixtures/reference`: `mentions.json`, per chunk `[form ordinal, label, score]`, and
                          `entities.json`, the structural layer after every batch, the name layer and the bridge cases

A form ordinal numbers the canonical forms by first appearance (chunk order, then the cache row's mention order),
which are the prototype's anchor ids for every prefix of the corpus. A name's id is the lowest ordinal whose word form
it is. A digest is the SHA-256 of the compact JSON of a sorted list of pairs (`[[0,1],[1,2]]`, no spaces): incidence
`[chunk row, ordinal]`, co-mention `[lower ordinal, higher ordinal]`, name incidence `[chunk row, name id]`.

A bridge case holds the prototype's draws (its two seeds, the chunk whose first sentence is the question, the names
that sentence holds, the chunks bridged from the seeds) and the bridge ranking of the stand-in query x[s] + x[s + 1]:
its six best chunks and their scores, ties in chunk-row order (plan decision 14). The ranking's own seeds, the base's
best two, lead it (`top[:2]`): their score is the base plus `lam` + 1, a bonus at most `lam`. Chunks s and s + 1 tie
in exact arithmetic; float32 orders their base scores, which changes no score of the ranking. A case whose second and
third base scores differ by less than 1e-6 is marked `seed_tie`: float32 then picks the second seed, and a comparison
takes `top[:2]` as the seeds.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import numpy as np
from parity import FIXTURE, JOURNAL_SHA256, environment, prototype

CACHE_SHA256 = "dc9f494e09b59c4a091ef4f0342e0f9c613acf800310b1bfe5df4ac275916cdd"  # mentions.jsonl of the journal
CAPS = {"max_degree": 50, "link_degree": 10, "bridge_degree": 100}  # the prototype's defaults (`absolute` profile)
COUNTS = ("anchors", "singleton_anchors", "hub_anchors", "bridging_anchors", "attachments", "comention_edges")
CASES, LAM = 200, 0.2  # as the prototype's own check of the bridge expansion ran
TOP = 6  # the top 5 and the score below the cut, for the 1e-6 swap rule (plan decision 16)


def pairs_sha256(pairs: Iterable[tuple[Any, Any]]) -> str:
    ordered = sorted((int(a), int(b)) for a, b in pairs)
    return hashlib.sha256(json.dumps(ordered, separators=(",", ":")).encode()).hexdigest()


def layer(
    chunks: list[list[list[Any]]], n: int, max_degree: int, link_degree: int
) -> tuple[list[set[int]], Counter[int], set[int], set[tuple[int, int]]]:
    """The forms each of the first `n` chunks holds, each form's chunk count, the bridging forms and the co-mention
    pairs `(lower, higher)` of the prototype's `EntityGraph.build`, from form ordinals alone."""
    assert n <= len(chunks), "a prefix of the corpus"
    held = [{mention[0] for mention in chunk} for chunk in chunks[:n]]
    degree = Counter(form for forms in held for form in forms)
    bridging = {form for form, count in degree.items() if 2 <= count <= max_degree}
    linked = [[form for form in forms if form in bridging and degree[form] <= link_degree] for forms in held]
    return held, degree, bridging, {(a, b) for forms in linked for a in forms for b in forms if a < b}


def structural(chunks: list[list[list[Any]]], n: int, max_degree: int, link_degree: int) -> dict[str, Any]:
    """The counts and digests of the prototype's `EntityGraph.build` over the first `n` chunks, from form ordinals
    alone: the tests' reference implementation of the structural layer (04 §7.3)."""
    held, degree, bridging, comention = layer(chunks, n, max_degree, link_degree)
    incidence = [(row, form) for row, forms in enumerate(held) for form in forms if form in bridging]
    return {
        "anchors": len(degree),
        "singleton_anchors": sum(count < 2 for count in degree.values()),
        "hub_anchors": sum(count > max_degree for count in degree.values()),
        "bridging_anchors": len(bridging),
        "attachments": len(incidence),
        "comention_edges": len(comention),
        "incidence_sha256": pairs_sha256(incidence),
        "comention_sha256": pairs_sha256(comention),
    }


def write(path: Path, head: dict[str, Any], key: str, items: list[Any]) -> None:
    """`head` with `key` holding `items`, one item per line (reviewable diffs)."""
    lines = ",\n".join(json.dumps(item, separators=(",", ":")) for item in items)
    path.write_text(json.dumps(head)[:-1] + f', "{key}": [\n{lines}\n]}}\n', encoding="utf-8", newline="\n")


def journal() -> tuple[list[str], dict[str, Any], dict[str, list[Any]], list[str]]:
    """The journal's chunk texts, the mention cache's header, its rows by key and each chunk's key, checksums
    verified and no chunk without a row."""
    folder = Path(os.environ["IG_REFERENCE_JOURNAL"])
    for name, expected in (JOURNAL_SHA256 | {"mentions.jsonl": CACHE_SHA256}).items():
        if hashlib.sha256((folder / name).read_bytes()).hexdigest() != expected:
            sys.exit(f"{name}: SHA-256 differs from the recorded journal")
    with (folder / "chunks.jsonl").open(encoding="utf-8") as lines:
        texts = [json.loads(line)["text"] for line in lines]
    cache_lines = (folder / "mentions.jsonl").read_text(encoding="utf-8").splitlines()
    header, *rows = (json.loads(line) for line in cache_lines if line.strip())
    cache = {row["id"]: row["mentions"] for row in rows}
    keys = [hashlib.sha1(text.encode("utf-8")).hexdigest()[:16] for text in texts]  # the prototype's cache key
    if missing := sum(key not in cache for key in keys):
        sys.exit(f"{missing} chunks have no row in the mention cache")
    return texts, header, cache, keys


def capture() -> int:
    texts, header, cache, keys = journal()
    graph_code, mention_code, query_code = (
        prototype(f"v4_entity_bridges.{name}") for name in ("graph", "mentions", "query")
    )
    forms = mention_code.anchor_forms(cache, keys)
    ordinal: dict[str, int] = {}
    mentions = []
    for key, chunk_forms in zip(keys, forms, strict=True):
        if len(set(chunk_forms)) != len(chunk_forms):
            sys.exit(f"cache row {key} repeats a canonical form")
        rows_of_chunk = zip(chunk_forms, cache[key], strict=True)
        mentions.append(
            [[ordinal.setdefault(form, len(ordinal)), label, score] for form, (_, label, score) in rows_of_chunk]
        )

    batch_ends = json.loads((FIXTURE / "fixture.json").read_text(encoding="utf-8"))["batch_ends"]
    if batch_ends[-1] != len(texts):
        sys.exit("the batches of fixture.json do not cover the journal")
    batches = []
    for n in batch_ends:
        graph = graph_code.EntityGraph.build(forms, n, CAPS["max_degree"], CAPS["link_degree"])
        column = np.array([ordinal[form] for form in graph.anchors], dtype=np.int64)
        held, links = graph.incidence.tocoo(), graph.links.tocoo()
        upper = links.row < links.col  # each co-mention edge once
        batches.append(
            {key: graph.counts[key] for key in COUNTS}
            | {
                "incidence_sha256": pairs_sha256(zip(held.row, column[held.col], strict=True)),
                "comention_sha256": pairs_sha256(zip(column[links.row[upper]], column[links.col[upper]], strict=True)),
            }
        )
        print(json.dumps({"chunks": n} | {key: graph.counts[key] for key in COUNTS}), flush=True)

    names = graph_code.EntityGraph.names(texts, forms, CAPS["bridge_degree"])
    name_id: dict[str, int] = {}
    for form, number in ordinal.items():  # ordinals ascend, so the first is the lowest
        name_id.setdefault(mention_code.words(form), number)
    name_column = np.array([name_id[name] for name in names.anchors], dtype=np.int64)
    held = names.incidence.tocoo()
    bridging_names = set(name_column.tolist())
    name_layer = {key: names.counts[key] for key in COUNTS if key != "comention_edges"} | {
        "names_bridging": sum(name_id[mention_code.words(form)] in bridging_names for form in ordinal),  # entities
        "incidence_sha256": pairs_sha256(zip(held.row, name_column[held.col], strict=True)),
    }
    print(json.dumps({"names": name_layer}), flush=True)

    x = np.load(FIXTURE / "vectors.npy")
    if hashlib.sha256(x.tobytes()).hexdigest() != JOURNAL_SHA256["embeddings.mmap"]:  # the rankings' vectors
        sys.exit("vectors.npy: SHA-256 differs from the recorded journal")
    rng = np.random.default_rng(0)
    cases = []
    for _ in range(CASES):  # the recipe of the prototype's check, draw by draw
        seeds = sorted(rng.choice(len(x), 2, replace=False).tolist())
        question_chunk = int(rng.integers(len(x)))
        asked = names.named_in(re.split(r"(?<=[.!?])\s", texts[question_chunk])[0])
        bridged = np.flatnonzero(names.bridges(np.array([seeds]), [asked])[0])
        q = x[seeds[0]] + x[(seeds[0] + 1) % len(x)]  # the stand-in query vector
        q /= np.linalg.norm(q)
        base = x @ q
        top = np.argsort(-base, kind="stable")[:2][None, :]
        scores = query_code.bridge_ranking(names, x, base[None, :], top, q[None, :], [asked], LAM)[0]
        best = np.argsort(-scores, kind="stable")[:TOP]
        cases.append(
            {
                "seeds": seeds,
                "question_chunk": question_chunk,
                "asked": sorted({int(name_column[j]) for j in asked}),
                "bridged": bridged.tolist(),
                "seed_tie": bool(np.sort(base)[-2] - np.sort(base)[-3] < 1e-6),
                "top": best.tolist(),
                "scores": scores[best].tolist(),
            }
        )

    stale = len(cache) - len(set(keys))
    write(
        FIXTURE / "mentions.json",
        {
            "cache": {"sha256": CACHE_SHA256, "header": header, "rows": len(cache), "stale_rows": stale},
            "forms": len(ordinal),
        },
        "chunks",
        mentions,
    )
    head = {"caps": CAPS, "lam": LAM, "batches": batches, "names": name_layer, "environment": environment()}
    write(FIXTURE / "entities.json", head, "cases", cases)
    return 0


if __name__ == "__main__":
    sys.exit(capture())
