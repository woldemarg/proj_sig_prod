"""The gate corpus (plan WP4.2, decision 17): the MuSiQue passages through the service path, and its name layer held
against the prototype's.

    <the prototype's interpreter> tools/retrieval/gate_corpus.py names <names.json>
    uv run python tools/retrieval/gate_corpus.py build <corpus_id> <names.json>

Both read the saved set (`IG_RETRIEVAL_DATA`, checked against its sums). `names`, in the prototype's interpreter
(`IG_PROTOTYPE_DIR`), projects the recorded mention forms onto the passages as the bridge query's name layer does
(`EntityGraph.names`, bridge degree 100) and writes the layer's counts and the SHA-256 of its (passage, bridging name)
pairs and of all its pairs. `build` runs on the host against the Compose project. It binds the corpus, through the
operations API, to `profiles.json` (a chunk a passage; the recorded Qwen3 vectors), the parity extractor, the `exact`
resolution and the structural `absolute` caps, and to no `growth` profile: the corpus has no latent layer and no
epoch. It imports the recorded mentions as role `entity`, then the passages as role `ingestion`
(`ig_ingestion.journal`): one document and one chunk a passage, in passage-id order, in eight batches. It waits until
the structural layer has applied the eighth, prints each batch's extraction, resolution and build times and feed rows,
and compares the corpus's name layer, read from its links, with `names.json`: exit 1 on a difference. A second run
imports nothing and checks again. `IG_ADMIN_DATABASE_URL` reaches the project's PostgreSQL as an administrator,
`IG_API_URL` the proxy (`http://127.0.0.1:8080` unless set), with the admin token in `IG_API_TOKEN`.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import time
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from spike import data, jsonl, text

if TYPE_CHECKING:
    from ig_ingestion.journal import Source

PROFILES: list[dict[str, Any]] = json.loads(Path(__file__).with_name("profiles.json").read_text(encoding="utf-8"))
SERVICE = {("extractor", "parity"), ("resolution", "exact"), ("structural", "absolute")}  # the services' own
BATCHES, BRIDGE_DEGREE = 8, 100
COUNTED = ("anchors", "singleton_anchors", "hub_anchors", "bridging_anchors", "attachments")  # the prototype's keys
API = f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1"
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
ADMIN = os.environ.get("IG_ADMIN_DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/insightgraph")  # Compose
TIMED = {"extraction": "entity.extract", "resolution": "entity.resolve", "build": "graph.build_structural"}
NAMES = """
SELECT DISTINCT d.external_id, f.form_words FROM entity.links l
JOIN entity.forms f ON (f.corpus_id, f.entity_id, f.origin) = (l.corpus_id, l.entity_id, 'canonical')
JOIN ingestion.chunks c ON (c.corpus_id, c.chunk_id) = (l.corpus_id, l.chunk_id)
JOIN ingestion.documents d ON d.document_id = c.document_id
WHERE l.corpus_id = %s AND l.link_type = 'name'
"""
FEED = """
SELECT batch_seq, count(*), count(*) FILTER (WHERE link_type = 'name') FROM entity.link_changes
WHERE corpus_id = %s GROUP BY batch_seq ORDER BY batch_seq
"""


def source(passages: list[dict[str, Any]], vectors: np.ndarray) -> Source:
    """One document and one chunk a passage, in passage-id order (the reference's tie order), in eight batches;
    `vectors` are the saved file's, which is in that order."""
    from ig_ingestion.journal import Source

    if len(passages) != len(vectors):
        raise ValueError(f"{len(passages)} passages, {len(vectors)} vectors")
    ordered = sorted(passages, key=lambda p: p["passage_id"])
    ends = np.cumsum([len(part) for part in np.array_split(np.arange(len(ordered)), BATCHES)]).tolist()
    ids = [p["passage_id"] for p in ordered]
    return Source(ids, [text(p) for p in ordered], vectors, list(range(1, len(ids) + 1)), ends)


def by_text(passages: list[dict[str, Any]], rows: dict[str, Any]) -> dict[str, Any]:
    """The recorded mentions by their passage's text, as the mention store keys them; refuses a passage without."""
    if missing := sum(p["passage_id"] not in rows for p in passages):
        raise ValueError(f"{missing} passages have no mention row")
    return {text(p): rows[p["passage_id"]] for p in passages}


def layer(pairs: Iterable[tuple[str, str]], bridge_degree: int) -> dict[str, Any]:
    """A name layer's counts, as the prototype's `EntityGraph.build` names them, from its (passage, name) pairs; the
    projected pairs; the SHA-256 of the bridging pairs (the prototype's incidence) and of every pair."""
    held: dict[str, set[str]] = defaultdict(set)
    for passage, name in pairs:
        held[name].add(passage)
    degree = [len(passages) for passages in held.values()]
    every = sorted([p, name] for name, ps in held.items() for p in ps)
    bridging = [[p, name] for p, name in every if 2 <= len(held[name]) <= bridge_degree]
    return {
        "anchors": len(held),
        "singleton_anchors": sum(d < 2 for d in degree),
        "hub_anchors": sum(d > bridge_degree for d in degree),
        "bridging_anchors": sum(2 <= d <= bridge_degree for d in degree),
        "attachments": len(bridging),
        "projected": sum(degree),
        "incidence_sha256": sha256(bridging),
        "pairs_sha256": sha256(every),
    }


def sha256(pairs: list[list[str]]) -> str:
    return hashlib.sha256(json.dumps(pairs, separators=(",", ":")).encode()).hexdigest()


def names(out: Path) -> int:
    """The prototype's name layer on the passages, in its interpreter."""
    root = data()
    sys.path.insert(0, os.environ["IG_PROTOTYPE_DIR"])
    graph, mentions = (importlib.import_module(f"v4_entity_bridges.{m}") for m in ("graph", "mentions"))
    passages = list(jsonl(root / "passages.jsonl"))
    _, *rows = jsonl(root / "mentions.jsonl")  # a header, then a row per passage
    ids = [p["passage_id"] for p in passages]
    forms = mentions.anchor_forms({row["id"]: row["mentions"] for row in rows}, ids)
    projected = mentions.projected_forms([text(p) for p in passages], forms)
    built = graph.EntityGraph.build(projected, len(passages), BRIDGE_DEGREE, 0)
    counted = layer(((pid, name) for pid, held in zip(ids, projected, strict=True) for name in held), BRIDGE_DEGREE)
    rows_of, columns = built.incidence.nonzero()
    own = sha256(sorted([ids[r], built.anchors[c]] for r, c in zip(rows_of, columns, strict=True)))
    if [counted[k] for k in (*COUNTED, "incidence_sha256")] != [*(built.counts[k] for k in COUNTED), own]:
        sys.exit(f"the counted layer differs from the prototype's: {counted}, {built.counts}")
    out.write_text(json.dumps(counted, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(counted))
    return 0


def call(method: str, path: str, **kwargs: Any) -> Any:
    import httpx

    response = httpx.request(method, f"{API}{path}", headers=HEADERS, **kwargs)
    assert response.is_success, (method, path, response.status_code, response.text)
    return response.json()


def jobs(corpus_id: str, status: str, job_type: str | None = None) -> list[dict[str, Any]]:
    query = {"corpus_id": corpus_id, "status": status} | ({"job_type": job_type} if job_type else {})
    items: list[dict[str, Any]] = call("GET", "/jobs", params=query, timeout=60)["items"]
    return items


def build(corpus_id: str, names_json: Path) -> int:
    """The gate corpus through the Compose project; its name layer against the prototype's."""
    import psycopg
    from ig_common.profiles import profile_set
    from ig_entity import mentions
    from ig_ingestion import journal

    expected = json.loads(names_json.read_text(encoding="utf-8"))
    root = data()
    passages = list(jsonl(root / "passages.jsonl"))
    manifest = json.loads((root / "results" / "manifest.json").read_text(encoding="utf-8"))
    built = source(passages, np.load(root / "embeddings" / f"{manifest['embedding_keys']['passages']}.npy"))
    header, *rows = jsonl(root / "mentions.jsonl")
    service = [p for p in profile_set("ig_entity") + profile_set("ig_graph") if (p["kind"], p["name"]) in SERVICE]
    bound = {p["kind"]: call("POST", "/profiles", json=p, timeout=60)["profile_id"] for p in PROFILES + service}
    call("PUT", f"/corpora/{corpus_id}", json={"title": "the gate corpus", "profiles": bound}, timeout=60)
    started = time.monotonic()
    with psycopg.connect(ADMIN, autocommit=True) as conn:
        conn.execute("SET ROLE entity")
        stored = mentions.load(conn, header, by_text(passages, {row["id"]: row["mentions"] for row in rows}))
        conn.execute("SET ROLE ingestion")
        sealed = journal.load(conn, corpus_id, built, PROFILES)
        conn.execute("RESET ROLE")
    print(json.dumps({"texts_stored": stored, "sealed": sealed, "seconds": round(time.monotonic() - started)}))
    while len(jobs(corpus_id, "succeeded", "graph.build_structural")) < BATCHES:
        if stopped := [job for status in ("dead", "cancelled") for job in jobs(corpus_id, status)]:
            sys.exit(f"stopped jobs: {[(job['job_type'], job['status'], job['scope']) for job in stopped]}")
        time.sleep(10)
    print(f"built after {time.monotonic() - started:.0f} s\n")

    took = {
        name: {
            job["scope"]["id"]: datetime.fromisoformat(job["finished_at"]) - datetime.fromisoformat(job["started_at"])
            for job in jobs(corpus_id, "succeeded", job_type)
        }
        for name, job_type in TIMED.items()
    }
    with psycopg.connect(ADMIN) as conn:
        feed = {seq: (added, name_links) for seq, added, name_links in conn.execute(FEED, (corpus_id,))}
        service_layer = layer(conn.execute(NAMES, (corpus_id,)).fetchall(), BRIDGE_DEGREE)
    print("| batch | chunks | " + " | ".join(f"{name}, s" for name in TIMED) + " | feed rows | of them name links |")
    print("|---:|---:|" + "---:|" * len(TIMED) + "---:|---:|")
    sizes = np.diff([0, *built.batch_ends]).tolist()
    for seq, size in enumerate(sizes, 1):
        rows_added, name_rows = feed.get(seq, (0, 0))  # a batch without link changes has no feed row
        seconds = " | ".join(f"{took[name][str(seq)].total_seconds():.1f}" for name in TIMED)
        print(f"| {seq} | {size:,} | {seconds} | {rows_added:,} | {name_rows:,} |")
    same = service_layer == expected
    print(f"\nthe name layer: {'equal' if same else 'DIFFERS'}")
    print(json.dumps({"service": service_layer, "prototype": expected}, indent=1))
    return int(not same)


def main() -> int:
    command, *args = sys.argv[1:]
    if command == "names":
        return names(Path(args[0]))
    if command == "build":
        return build(args[0], Path(args[1]))
    sys.exit(f"unknown command {command}: names or build")


if __name__ == "__main__":
    sys.exit(main())
