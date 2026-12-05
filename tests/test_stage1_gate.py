"""The Stage 1 gate in one process (12 Stage 1; 02 §10, end to end; criterion 4 of 09 §11).

Uploads through the ingestion API are made ready by its worker, against the fake gateway of the worker's tests; a seal
through the API makes a batch; the scheduler starts the graph's stages on it, which the stub workers of the Stage 0
gate run. A consumer connected as role `graph` reads each batch's chunks and their vectors and, for any chunk, which
stages its batch has completed.
"""

from collections import defaultdict
from pathlib import Path

from fastapi.testclient import TestClient
from ig_ingestion import api
from pgtest import connect, needs_database, role_url
from pipelinetest import running, until
from test_ingestion_api import OPERATOR, READER, register
from test_ingestion_worker import DIMENSIONS, DOCUMENTS, TEXT, Gateway, bind, run
from test_stub_pipeline import GROW, PUBLISH, start_graph, stubs, working

pytestmark = needs_database
SEAL = "/v1/corpora/c/batches:seal"
PROGRESS = """
SELECT b.batch_seq, b.chunk_id, p.job_type, p.status
FROM ingestion_api.batch_chunks_v1 b JOIN pipeline_api.batch_progress_v1 p USING (corpus_id, batch_seq)
WHERE b.corpus_id = 'c' AND b.op = 'add'
"""
BATCHES = """
SELECT batch_seq, op, count(*), count(v.chunk_id), max(vector_dims(v.vector))
FROM ingestion_api.batch_chunks_v1 b LEFT JOIN ingestion_api.chunk_vectors_v1 v USING (corpus_id, chunk_id)
WHERE b.corpus_id = 'c' GROUP BY 1, 2 ORDER BY 1, 2
"""


def stages(url: str) -> dict[int, set[tuple[str, str]]]:
    """For each chunk a batch added, read as `graph`: the stages of its batch, as (job type, status)."""
    by_chunk: dict[tuple[int, int], set[tuple[str, str]]] = defaultdict(set)
    with connect(url, "graph") as consumer:
        for seq, chunk, job_type, status in consumer.execute(PROGRESS):
            by_chunk[seq, chunk] |= {(job_type, status)} if job_type else set()
    by_batch: dict[int, set[tuple[str, str]]] = {}
    for (seq, _), found in by_chunk.items():
        assert by_batch.setdefault(seq, found) == found  # every chunk of a batch shows the batch's stages
    return by_batch


def test_uploads_become_sealed_batches_that_a_graph_consumer_reads_with_their_stages(url: str, tmp_path: Path) -> None:
    bind(url)
    with connect(url, "coordinator") as coordinator:
        growth = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', 'growth', %s)"
        coordinator.execute(growth, (start_graph(url),))
    gateway = Gateway()
    app = api.create(role_url(url, "ingestion"), tmp_path, 2**16, {"text/plain"}, 400)
    with TestClient(app) as client:
        first = [register(client, name, f"{name} {TEXT}".encode()).json() for name in ("a", "b")]
        while run(url, tmp_path, gateway):
            pass
        with running(url), working(url, stubs()):
            assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 1
            assert until(lambda: stages(url) == {1: {(GROW, "succeeded"), (PUBLISH, "succeeded")}})
        register(client, "a", b"a new version")
        while run(url, tmp_path, gateway):
            pass
        with running(url):  # no graph worker: the second batch's growth waits
            assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 2
            assert until(lambda: stages(url).get(2) == {(GROW, "queued")})
        counts = [client.get(f"{DOCUMENTS}/{d['document_id']}", headers=READER).json()["versions"] for d in first]
    [a1, a2], [b1] = ([v["chunk_count"] for v in versions] for versions in counts)
    assert stages(url) == {1: {(GROW, "succeeded"), (PUBLISH, "succeeded")}, 2: {(GROW, "queued")}}
    with connect(url, "graph") as consumer:
        batches = consumer.execute(BATCHES).fetchall()
    # the second batch adds the new version's chunks and retires the old one's (criterion 4 of 02 §10)
    d = DIMENSIONS
    assert batches == [(1, "add", a1 + b1, a1 + b1, d), (2, "add", a2, a2, d), (2, "retire", a1, a1, d)]
