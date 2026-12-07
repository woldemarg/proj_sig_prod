"""The Compose project's end-to-end check of Stage 1 (02 §10; 12 Stage 1), run inside its ingestion container:

    docker compose -f deploy/compose/compose.yaml exec -T ingestion python - < tools/compose/e2e.py

With a role token other than the default, add `-e IG_API_TOKEN=<token>` after `exec -T`.

It runs through the proxy, the coordinator and ingestion APIs, the ingestion worker, the LLM gateway and the stub:
- two uploads become `ready` and a seal makes a batch;
- a new version of one becomes `ready` and the next seal adds its chunks and retires the old ones;
- a consumer connected as role `graph` reads both batches through `ingestion_api.batch_chunks_v1` and the vectors of
  what they add through `ingestion_api.chunk_vectors_v1`.

Each run uses a corpus of its own; an assertion that fails exits non-zero.
"""

import json
import os
import time
import uuid
from typing import Any

import httpx
import psycopg
from ig_ingestion.journal import PROFILES

API = os.environ.get("IG_API_URL", "http://proxy:8080")  # the proxy, as the project's containers reach it
GRAPH = f"postgresql://graph:{os.environ.get('IG_GRAPH_DB_PASSWORD', 'graph')}@postgres:5432/insightgraph"
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
PARITY = {profile["kind"]: profile["config"] for profile in json.loads(PROFILES.read_text(encoding="utf-8"))}
CHUNKING = PARITY["chunking"] | {"chunk_size": 200, "chunk_overlap": 20}  # smaller: more chunks a document
EMBEDDING = PARITY["embedding"] | {"centring": "none"}  # the parity route, vectors kept as the model gives them
BATCHES = """
SELECT batch_seq, op, count(*), count(v.chunk_id), max(vector_dims(v.vector))
FROM ingestion_api.batch_chunks_v1 b LEFT JOIN ingestion_api.chunk_vectors_v1 v USING (corpus_id, chunk_id)
WHERE b.corpus_id = %s GROUP BY 1, 2 ORDER BY 1, 2
"""


def call(method: str, url: str, **kwargs: Any) -> Any:
    response = httpx.request(method, url, headers=HEADERS, timeout=60, **kwargs)
    assert response.is_success, (method, url, response.status_code, response.text)
    return response.json()


def ready(documents: str, document_id: str, versions: int) -> list[int]:
    """The chunk counts of the document's versions once its latest is `ready`."""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        body = call("GET", f"{documents}/{document_id}")
        if len(body["versions"]) == versions and body["state"] in ("ready", "failed"):
            assert body["state"] == "ready", body
            return [version["chunk_count"] for version in body["versions"]]
        time.sleep(0.5)
    raise AssertionError(f"document {document_id} not ready in time")


def main() -> None:
    corpus = f"e2e-{uuid.uuid4().hex[:8]}"
    profiles = {
        kind: call("POST", f"{API}/v1/profiles", json={"kind": kind, "name": corpus, "config": config})["profile_id"]
        for kind, config in (("chunking", CHUNKING), ("embedding", EMBEDDING))
    }
    call("PUT", f"{API}/v1/corpora/{corpus}", json={"title": corpus, "profiles": profiles})
    documents, seal = f"{API}/v1/corpora/{corpus}/documents", f"{API}/v1/corpora/{corpus}/batches:seal"

    def upload(external_id: str, text: str) -> str:
        files = {"file": ("upload.txt", text.encode(), "text/plain")}
        body = call("POST", documents, data={"external_id": external_id, "title": external_id}, files=files)
        return str(body["document_id"])

    words = " ".join(f"word{i % 97}" for i in range(400))
    a, b = upload("a", f"First.\n\n{words}"), upload("b", f"Other.\n\n{words} end")
    [a1], [b1] = ready(documents, a, 1), ready(documents, b, 1)
    assert call("POST", seal)["batch_seq"] == 1
    upload("a", f"Second.\n\n{words} more")
    _, a2 = ready(documents, a, 2)
    assert call("POST", seal)["batch_seq"] == 2
    with psycopg.connect(GRAPH) as consumer:
        batches = consumer.execute(BATCHES, (corpus,)).fetchall()
    assert batches == [(1, "add", a1 + b1, a1 + b1, 384), (2, "add", a2, a2, 384), (2, "retire", a1, a1, 384)], batches
    print(f"e2e passed: corpus {corpus}, batches {batches}")


if __name__ == "__main__":
    main()
