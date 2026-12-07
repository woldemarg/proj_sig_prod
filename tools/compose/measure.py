"""The measurements of Stage 1 (12 Stage 1; 11 §8; 09 §12 Q-3) on the Compose project, run inside its ingestion
container, which holds the service's code, its database role and its gateway token:

    docker compose -f deploy/compose/compose.yaml exec -T ingestion python - < tools/compose/measure.py

With a role token other than the default, add `-e IG_API_TOKEN=<token>` after `exec -T`.

1. Embedding throughput by request size, through the gateway to the embedding stub, as the worker calls it.
2. The insert rate of chunks and of their vectors, a statement of many rows as the worker writes them, in a
   transaction that is rolled back.
3. The per-corpus append lock (Q-3): events a second from concurrent writers on one corpus, against as many corpora.
4. Documents of the reference corpus's mean size through the whole path, from upload until every one is `ready`.

It prints Markdown tables. The vectors come from the stub, not a model: the numbers measure the path, not a model.
"""

import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import psycopg
from ig_common import gateway
from ig_common.worker import envelope
from ig_ingestion import worker
from ig_ingestion.journal import PROFILES
from psycopg.types.json import Jsonb

API = os.environ.get("IG_API_URL", "http://proxy:8080")  # the proxy, as the project's containers reach it
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
DATABASE = os.environ["IG_DATABASE_URL"]  # role ingestion
PARITY = {profile["kind"]: profile["config"] for profile in json.loads(PROFILES.read_text(encoding="utf-8"))}
EMBEDDING = PARITY["embedding"] | {"centring": "none"}  # the parity route, vectors kept as the model gives them
TEXT = " ".join(f"word{i % 89}" for i in range(140))  # about 1,000 characters, the size of a parity chunk


def call(method: str, url: str, **kwargs: Any) -> Any:
    response = httpx.request(method, url, headers=HEADERS, timeout=120, **kwargs)
    assert response.is_success, (method, url, response.status_code, response.text)
    return response.json()


def corpus(name: str) -> dict[str, str]:
    """A corpus bound to the parity chunking and a full-precision embedding profile; the profiles' ids by kind."""
    profiles = {
        kind: call("POST", f"{API}/v1/profiles", json={"kind": kind, "name": name, "config": config})["profile_id"]
        for kind, config in (("chunking", PARITY["chunking"]), ("embedding", EMBEDDING))
    }
    call("PUT", f"{API}/v1/corpora/{name}", json={"title": name, "profiles": profiles})
    return profiles


def embeddings() -> None:
    client = gateway.client(os.environ["IG_LLM_GATEWAY_URL"], os.environ["IG_SERVICE_TOKEN"], "ingestion")
    texts = 256
    print("\n| texts a request | requests | texts a second | ms a request |\n|---|---|---|---|")
    for size in (1, 8, 32, 64):
        body = {"model": EMBEDDING["route"], "input": [TEXT] * size, "input_type": "passage"}
        client.post("/v1/embeddings", json=body).raise_for_status()  # warm
        start = time.perf_counter()
        for _ in range(texts // size):
            client.post("/v1/embeddings", json=body).raise_for_status()
        elapsed = time.perf_counter() - start
        print(f"| {size} | {texts // size} | {texts / elapsed:,.0f} | {1000 * elapsed / (texts // size):,.1f} |")


def inserts(profiles: dict[str, str], name: str) -> None:
    rows = 1000
    vector = "[" + ",".join(["0.05103103630798288"] * 384) + "]"
    with psycopg.connect(DATABASE) as conn, conn.transaction(force_rollback=True):
        [(document,)] = conn.execute(
            "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version)"
            " VALUES (%s, 'measure', 'measure', 1) RETURNING document_id",
            (name,),
        ).fetchall()
        conn.execute(
            "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state,"
            " chunking_profile, embedding_profile) VALUES (%s, 1, repeat('0', 64), 'processing', %s, %s)",
            (document, profiles["chunking"], profiles["embedding"]),
        )
        conn.execute(worker.SECTION, (document, 1, profiles["chunking"], TEXT, len(TEXT)))
        [(section,)] = conn.execute("SELECT section_id FROM ingestion.sections WHERE document_id = %s", (document,))
        start = time.perf_counter()
        conn.execute(worker.CHUNKS, (name, document, 1, profiles["chunking"], section, [TEXT] * rows, [0] * rows))
        chunks = time.perf_counter() - start
        ids = [
            chunk
            for (chunk,) in conn.execute("SELECT chunk_id FROM ingestion.chunks WHERE document_id = %s", (document,))
        ]
        start = time.perf_counter()
        conn.execute(worker.VECTORS, (name, profiles["embedding"], ids, [vector] * rows))
        vectors = time.perf_counter() - start
    print("\n| rows of one statement | chunks a second | vectors a second (384 dimensions) |\n|---|---|---|")
    print(f"| {rows} | {rows / chunks:,.0f} | {rows / vectors:,.0f} |")


def event(corpus_id: str) -> dict[str, Any]:
    document, cause = str(uuid.uuid4()), str(uuid.uuid4())
    payload = {"document_id": document, "document_version": 1, "chunking_profile": "p", "embedding_profile": "p"}
    return envelope(
        worker.READY,
        f"document:{document}",
        payload | {"chunk_count": 1},
        producer="ingestion",
        corpus_id=corpus_id,
        correlation_id=cause,
        causation_id=cause,
    )


def append_lock(name: str) -> None:
    per_writer = 200
    others = [f"{name}-{i}" for i in range(8)]
    for other in others:
        corpus(other)

    def write(corpus_id: str) -> None:
        with psycopg.connect(DATABASE, autocommit=True) as conn:  # one transaction an event, as a document's finish
            for _ in range(per_writer):
                conn.execute("SELECT pipeline.publish_event(%s)", (Jsonb(event(corpus_id)),))

    print("\n| writers | events a second, one corpus | events a second, a corpus each |\n|---|---|---|")
    for writers in (1, 2, 4, 8):
        rates = []
        for targets in ([name] * writers, others[:writers]):
            start = time.perf_counter()
            with ThreadPoolExecutor(writers) as pool:
                list(pool.map(write, targets))
            rates.append(writers * per_writer / (time.perf_counter() - start))
        print(f"| {writers} | {rates[0]:,.0f} | {rates[1]:,.0f} |")


def documents(name: str) -> None:
    count, size = 40, 70_000  # the reference corpus: 40 documents, 3,115 parity chunks
    paragraph = (TEXT + ". ") * 4 + "\n\n"
    body = (paragraph * (size // len(paragraph) + 1))[:size]
    documents = f"{API}/v1/corpora/{name}/documents"
    start = time.perf_counter()
    ids = []
    for i in range(count):
        files = {"file": ("upload.txt", f"{i}\n\n{body}".encode(), "text/plain")}
        ids.append(call("POST", documents, data={"external_id": str(i), "title": str(i)}, files=files)["document_id"])
    registered = time.perf_counter() - start
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        states = [call("GET", f"{documents}/{d}") for d in ids]
        if all(s["state"] in ("ready", "failed") for s in states):
            break
        time.sleep(1)
    elapsed = time.perf_counter() - start
    assert all(s["state"] == "ready" for s in states), [s["state"] for s in states]
    chunks = sum(s["versions"][0]["chunk_count"] for s in states)
    print("\n| documents | chunks | registration, s | until all ready, s | documents a second | chunks a second |")
    print("|---|---|---|---|---|---|")
    print(
        f"| {count} | {chunks:,} | {registered:.1f} | {elapsed:.1f} | {count / elapsed:.2f} | {chunks / elapsed:,.0f} |"
    )


def main() -> None:
    name = f"measure-{uuid.uuid4().hex[:8]}"
    profiles = corpus(name)
    embeddings()
    inserts(profiles, name)
    append_lock(name)
    documents(name)


if __name__ == "__main__":
    main()
