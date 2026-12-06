"""`ingestion.process_document` and the sweep of failed versions on a real PostgreSQL (02 §7.2, §10 criteria 2–6).

Documents are registered through the ingestion API; the worker runs as role `ingestion` against a fake gateway that
checks its caller, validates every embeddings request against the gateway's contract and answers a unit vector a text.
"""

import hashlib
import json
import math
import threading
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from contracts import validate
from fastapi.testclient import TestClient
from ig_common.worker import Worker
from ig_ingestion import api, splitter, worker
from jsonschema import Draft202012Validator
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import logged_events, until
from test_ingestion_api import CURATOR, NEW_VERSION, OPERATOR, READER, TRACEPARENT, held, register

pytestmark = needs_database
ROUTE, MODEL, DIMENSIONS = "embedding_test", "provider/model-a", 4
# separators other than the splitter's usual ones: the worker applies the profile's
CHUNKING = {"type": "recursive_char", "chunk_size": 40, "chunk_overlap": 8, "separators": ["\n\n", " ", ""]}
EMBEDDING = {
    "route": ROUTE,
    "expected_model": MODEL,
    "dimensions": DIMENSIONS,
    "normalise": True,
    "query_prefix": "",
    "passage_prefix": "",
    "centring": "none",
    "storage": "full",
}
TEXT = "\ufeffFirst paragraph of the synthetic document, with words.\r\n\r\nSecond paragraph, ü and ж,\r\nlonger" + (
    " word" * 20
)
PER_REQUEST = 2
DOCUMENTS = "/v1/corpora/c/documents"
_contract = yaml.safe_load((Path(__file__).parents[1] / "docs/ssd/contracts/llm-gateway.openapi.yaml").read_text())
EMBEDDINGS_REQUEST = Draft202012Validator(
    {"$ref": "#/components/schemas/EmbeddingsRequest", "components": _contract["components"]}
)


def unit(text: str) -> list[float]:
    values = [b - 127.5 for b in hashlib.sha256(text.encode()).digest()[:DIMENSIONS]]
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


def error(status: int, code: str, retryable: bool) -> httpx.Response:
    """The gateway's answer with an error of the error model (10 §7)."""
    body = {"code": code, "message": "m", "retryable": retryable, "correlation_id": str(uuid.uuid4())}
    return httpx.Response(status, json={"error": body})


class Gateway:
    """The gateway's routes and embeddings, `vector` a text's vector. `failures` are answered first, one an
    embeddings request: a response, or an exception raised as the transport's."""

    def __init__(self) -> None:
        self.route = {"route": ROUTE, "capability": "embeddings", "provider": "stub", "model": MODEL}
        self.route |= {"dimensions": DIMENSIONS, "normalize": True, "query_prefix": "", "passage_prefix": ""}
        self.vector = unit
        self.failures: list[httpx.Response | Exception] = []
        self.requests: list[list[str]] = []
        self.during: Callable[[], None] | None = None  # called once, inside the first embeddings request
        self.down = 0  # requests of any kind refused first, as by a gateway that is not up
        self.heard: list[tuple[str | None, str | None]] = []  # each request's correlation id and traceparent

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert (request.headers["Authorization"], request.headers["X-Caller"]) == ("Bearer token", "ingestion")
        self.heard.append((request.headers.get("X-Correlation-Id"), request.headers.get("traceparent")))
        if self.down:
            self.down -= 1
            raise httpx.ConnectError("refused")
        if request.url.path == "/v1/routes":
            return httpx.Response(200, json={"routes": [self.route]})
        assert request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        EMBEDDINGS_REQUEST.validate(body)
        assert (body["model"], body["input_type"]) == (ROUTE, "passage")
        if self.during:
            self.during, during = None, self.during
            during()
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        self.requests.append(body["input"])
        # in reverse order: a vector's index places it
        data = [{"index": i, "embedding": self.vector(text)} for i, text in enumerate(body["input"])][::-1]
        usage = {"prompt_tokens": 0, "total_tokens": 0}
        answer = {"object": "list", "data": data, "model": MODEL, "route": ROUTE, "provider": "stub"}
        return httpx.Response(200, json=answer | {"dimensions": DIMENSIONS, "usage": usage})


def client_of(gateway: Gateway) -> httpx.Client:
    return worker.gateway("http://gateway", "token", httpx.MockTransport(gateway))


def bind(url: str, embedding: dict[str, Any] = EMBEDDING) -> dict[str, str]:
    """Corpus `c` binds a chunking and an embedding profile of these configurations; their ids by kind."""
    profiles = {}
    with connect(url, "coordinator") as conn:
        for kind, config in (("chunking", CHUNKING), ("embedding", embedding)):
            [(profile,)] = conn.execute(
                "SELECT pipeline.register_profile(%s, 'w', %s::jsonb)", (kind, json.dumps(config))
            ).fetchall()
            bound = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES ('c', %s, %s)"
            conn.execute(bound, (kind, profile))
            profiles[kind] = profile
    return profiles


@pytest.fixture
def client(url: str, blobs: Path) -> Iterator[TestClient]:
    bind(url)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain", "text/markdown"}, 400)
    with TestClient(app) as client:
        yield client


def run(url: str, blobs: Path, gateway: Gateway, deadline: float = 0.0) -> bool:
    """One job, if one is claimable, by a worker that validates its jobs and events."""
    process = worker.handler(blobs, client_of(gateway), PER_REQUEST, deadline)
    with Worker(role_url(url, "ingestion"), "ingestion", {worker.JOB: process}, validate=validate) as one:
        return one.run_once()


def sweep(url: str) -> int:
    with connect(url, "ingestion") as conn:
        return worker.sweep(conn)


def tables(url: str) -> list[list[tuple[Any, ...]]]:
    """Every row the worker writes, in a fixed order."""
    return [
        rows(url, "SELECT * FROM ingestion.documents ORDER BY document_id"),
        rows(url, "SELECT * FROM ingestion.document_versions ORDER BY document_id, document_version"),
        rows(url, "SELECT * FROM ingestion.sections ORDER BY section_id"),
        rows(url, "SELECT * FROM ingestion.chunks ORDER BY chunk_id"),
        rows(url, "SELECT chunk_id, embedding_profile, vector::text FROM ingestion.chunk_vectors ORDER BY 1"),
    ]


def job_state(url: str) -> list[tuple[str, int]]:
    return rows(url, "SELECT status, attempt FROM pipeline.jobs ORDER BY enqueue_seq")


def requeue(url: str) -> None:
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'queued', available_at = now(), finished_at = NULL")


def test_a_registered_document_is_chunked_embedded_and_made_ready_with_its_event(
    client: TestClient, url: str, blobs: Path
) -> None:
    body = register(client, "a", TEXT.encode()).json()
    gateway = Gateway()
    gateway.route["max_batch"] = 64  # above the worker's texts a request, which bound the requests
    assert run(url, blobs, gateway) and not run(url, blobs, gateway)
    text = TEXT.removeprefix("\ufeff").replace("\r\n", "\n")
    expected = splitter.split(text, 40, 8, CHUNKING["separators"])
    assert len(expected) > 2 * PER_REQUEST
    chunks = rows(
        url,
        "SELECT ordinal, c.text, c.char_start, c.char_end, c.section_id = s.section_id, s.text = %s, vector::real[]"
        " FROM ingestion.chunks c JOIN ingestion.sections s USING (section_id) JOIN ingestion.chunk_vectors"
        " USING (corpus_id, chunk_id) ORDER BY ordinal",
        text,
    )
    assert [row[:6] for row in chunks] == [(i, t, s, s + len(t), True, True) for i, (t, s) in enumerate(expected)]
    stored, sent = [x for row in chunks for x in row[6]], [x for t, _ in expected for x in unit(t)]
    assert all(math.isclose(a, b, rel_tol=1e-6) for a, b in zip(stored, sent, strict=True))  # stored as float4
    assert [len(texts) for texts in gateway.requests] == [
        min(PER_REQUEST, len(expected) - i) for i in range(0, len(expected), PER_REQUEST)
    ]
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    [version] = document["versions"]
    assert (document["state"], version["state"], version["stage"], version["chunk_count"]) == (
        "ready",
        "ready",
        None,
        len(expected),
    )
    assert version["ready_at"] is not None
    [ready] = [e for e in logged_events(url) if e["event_type"] == worker.READY]
    assert ready["subject"] == f"document:{body['document_id']}"
    assert ready["payload"]["chunk_count"] == len(expected)
    assert job_state(url) == [("succeeded", 1)]
    assert 'ig_ingestion_documents{state="ready"} 1' in client.get("/metrics").text


def test_a_job_that_runs_again_changes_no_row_and_one_after_a_crash_finds_what_was_written(
    client: TestClient, url: str, blobs: Path
) -> None:
    register(client, "a", TEXT.encode())
    gateway = Gateway()
    assert run(url, blobs, gateway)
    before, asked = tables(url), len(gateway.requests)
    requeue(url)
    assert run(url, blobs, gateway)
    assert tables(url) == before and len(gateway.requests) == asked  # criterion 2 of 02 §10
    assert job_state(url) == [("succeeded", 2)]
    with connect(url) as admin:  # an attempt that died part-way through the embed step
        last = "(SELECT max(chunk_id) FROM ingestion.chunks)"
        admin.execute(f"DELETE FROM ingestion.chunk_vectors WHERE chunk_id = {last}")
        admin.execute("UPDATE ingestion.document_versions SET state = 'processing', stage = 'embed', ready_at = NULL")
        admin.execute("UPDATE ingestion.documents SET state = 'processing'")
    requeue(url)
    assert run(url, blobs, gateway)
    assert tables(url)[2:] == before[2:]  # one set of sections, chunks and vectors
    assert gateway.requests[asked:] == [[rows(url, "SELECT text FROM ingestion.chunks ORDER BY chunk_id DESC")[0][0]]]


def test_identical_content_twice_makes_one_document_and_one_set_of_chunks(
    client: TestClient, url: str, blobs: Path
) -> None:
    for name in ("a", "a", "b"):  # the same upload again, then a duplicate in another document
        register(client, name, TEXT.encode())
    gateway = Gateway()
    while run(url, blobs, gateway):
        pass
    [(versions,)] = rows(url, "SELECT count(DISTINCT (document_id, document_version)) FROM ingestion.chunks")
    assert versions == 1 and job_state(url) == [("succeeded", 1)]


def test_a_new_version_supersedes_the_ready_one_in_one_batch_that_adds_and_retires(
    client: TestClient, url: str, blobs: Path
) -> None:
    gateway = Gateway()
    first = register(client, "a", b"one two three").json()
    assert run(url, blobs, gateway)
    assert client.post("/v1/corpora/c/batches:seal", headers=OPERATOR).json()["batch_seq"] == 1
    register(client, "a", TEXT.encode())
    assert run(url, blobs, gateway)
    document = client.get(f"{DOCUMENTS}/{first['document_id']}", headers=READER).json()
    assert [v["state"] for v in document["versions"]] == ["superseded", "ready"]
    assert client.post("/v1/corpora/c/batches:seal", headers=OPERATOR).json()["batch_seq"] == 2
    batches = client.get("/v1/corpora/c/batches", headers=READER).json()["items"]
    added = document["versions"][1]["chunk_count"]
    assert [(b["chunks_added"], b["chunks_retired"]) for b in batches] == [(1, 0), (added, 1)]  # criterion 4


def test_a_version_no_longer_current_when_its_job_runs_is_superseded_unprocessed(
    client: TestClient, url: str, blobs: Path
) -> None:
    first = register(client, "a", b"one").json()
    register(client, "a", b"two")
    gateway = Gateway()
    assert run(url, blobs, gateway) and run(url, blobs, gateway)
    document = client.get(f"{DOCUMENTS}/{first['document_id']}", headers=READER).json()
    assert [(v["state"], v["chunk_count"]) for v in document["versions"]] == [("superseded", 0), ("ready", 1)]
    assert [e["payload"]["document_version"] for e in logged_events(url) if e["event_type"] == worker.READY] == [2]


def test_the_worker_is_ready_once_the_gateway_reports_every_bound_embedding_profile(
    client: TestClient, url: str, blobs: Path
) -> None:
    other = Gateway()
    other.route["model"] = "provider/model-b"
    ready = worker.routes_ready(role_url(url, "ingestion"), client_of(other))
    assert not ready()  # criterion 6 of 02 §10
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400, ready)
    with TestClient(app) as process:
        assert process.get("/ready").status_code == 503
        other.route["model"] = MODEL
        assert process.get("/ready").status_code == 200
        other.route["model"] = "provider/model-b"
        assert process.get("/ready").status_code == 200  # checked until it passes once; each job checks again


def test_with_no_profile_it_embeds_under_bound_the_worker_is_ready_while_the_gateway_answers(url: str) -> None:
    gateway = Gateway()
    gateway.route["model"] = "provider/model-b"  # the route reports no profile of this test
    ready = worker.routes_ready(role_url(url, "ingestion"), client_of(gateway))
    gateway.down = 1
    assert not ready()  # the gateway does not answer
    assert ready()  # nothing bound to compare with
    journal = bind(url, EMBEDDING | {"centring": "running_mean"})  # the journal import's: never embedded under
    assert ready()
    with connect(url, "coordinator") as conn:  # criterion 6 of 02 §10: a profile bound later is checked
        register = "SELECT pipeline.register_profile('embedding', 'w', %s::jsonb)"
        [(profile,)] = conn.execute(register, (json.dumps(EMBEDDING),)).fetchall()
        rebind = "UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE profile_id = %s"
        conn.execute(rebind, (profile, journal["embedding"]))
    assert not ready()
    gateway.route["model"] = MODEL
    assert ready()


def test_a_bound_profile_without_prefixes_matches_a_route_without_them(url: str) -> None:
    bind(url, {name: value for name, value in EMBEDDING.items() if not name.endswith("_prefix")})
    assert worker.routes_ready(role_url(url, "ingestion"), client_of(Gateway()))()


FAILURES: dict[str, tuple[str, str, dict[str, Any]]] = {  # case: stage, code, what differs from a clean run
    "not utf-8": ("parse", "content_rejected", {"content": b"\xff\xfe not text"}),
    "a NUL character": ("parse", "content_rejected", {"content": b"one\x00two"}),
    "blob changed": ("fetch", "content_rejected", {"blob": b"other bytes"}),
    "blob missing": ("fetch", "not_found", {"blob": None}),
    "another model": ("embed", "profile_mismatch", {"route": {"model": "provider/model-b"}}),
    "route not normalised": ("embed", "profile_mismatch", {"route": {"normalize": False}}),
    "another passage prefix": ("embed", "profile_mismatch", {"route": {"passage_prefix": "passage: "}}),
    "vectors of another dimension": ("embed", "profile_mismatch", {"vector": lambda text: unit(text)[1:]}),
    "refused by the gateway": ("embed", "forbidden", {"failures": [error(403, "forbidden", False)]}),
}


@pytest.mark.parametrize("case", FAILURES)
def test_a_failure_no_retry_can_mend_kills_the_job_and_the_sweep_fails_the_version(
    client: TestClient, url: str, blobs: Path, case: str
) -> None:
    stage, code, given = FAILURES[case]
    content = given.get("content", TEXT.encode())
    body = register(client, "a", content).json()
    blob = blobs / hashlib.sha256(content).hexdigest()
    if "blob" in given:
        blob.unlink()
        if given["blob"]:
            blob.write_bytes(given["blob"])
    gateway = Gateway()
    gateway.route |= given.get("route", {})
    gateway.vector = given.get("vector", unit)
    gateway.failures += given.get("failures", [])
    assert run(url, blobs, gateway)
    assert job_state(url) == [("dead", 1)]
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "processing"
    assert sweep(url) == 1 and sweep(url) == 0
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    [version] = document["versions"]
    assert (document["state"], version["state"], version["stage"], version["error"]["code"]) == (
        "failed",
        "failed",
        stage,
        code,
    )
    [failed] = [e for e in logged_events(url) if e["event_type"] == worker.FAILED]
    assert failed["payload"] | {"error": None} == {
        "document_id": body["document_id"],
        "document_version": 1,
        "stage": stage,
        "error": None,
    }
    if stage == "embed":  # mended at the gateway: an operator's retry of the job alone makes the failed version ready
        with connect(url, "coordinator") as coordinator:
            coordinator.execute("SELECT pipeline.retry_job(job_id) FROM pipeline.jobs")
        assert run(url, blobs, Gateway())
        assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "ready"


def test_a_profile_the_worker_cannot_honour_kills_the_job_at_its_step(url: str, blobs: Path) -> None:
    bind(url, EMBEDDING | {"centring": "running_mean"})  # the journal import's profile (02 §3.2)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with TestClient(app) as client:
        register(client, "a", TEXT.encode())
    assert run(url, blobs, Gateway()) and sweep(url) == 1
    assert rows(url, "SELECT stage, error->>'code' FROM ingestion.document_versions") == [("embed", "profile_mismatch")]


def test_a_retryable_gateway_failure_is_retried_in_the_job_until_its_deadline_then_by_the_queue(
    client: TestClient, url: str, blobs: Path
) -> None:
    register(client, "a", TEXT.encode())
    gateway = Gateway()
    gateway.failures += [httpx.ConnectError("refused"), error(503, "upstream_error", True)]
    assert run(url, blobs, gateway, deadline=30)  # the pauses before the next requests are within the deadline
    assert job_state(url) == [("succeeded", 1)]
    register(client, "b", b"other text")
    gateway.failures.append(httpx.Response(502, text="a page of a proxy"))  # no error model: retryable as a 5xx
    assert run(url, blobs, gateway)  # no time left: the job fails for a queue retry, its version still processing
    assert job_state(url)[1] == ("queued", 1) and sweep(url) == 0
    assert rows(url, "SELECT error->>'code' FROM pipeline.jobs ORDER BY enqueue_seq")[1] == ("upstream_error",)
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET available_at = now()")
    assert run(url, blobs, gateway) and job_state(url)[1] == ("succeeded", 2)


def test_a_gateway_down_at_the_route_check_is_waited_for_and_hears_the_jobs_correlation(
    client: TestClient, url: str, blobs: Path
) -> None:
    register(client, "a", TEXT.encode(), headers=CURATOR | {"traceparent": TRACEPARENT})
    gateway = Gateway()
    gateway.down = 2  # as while it restarts: the job waits inside its deadline, the document stays processing (02 §8)
    assert run(url, blobs, gateway, deadline=30)
    assert job_state(url) == [("succeeded", 1)]
    [job] = rows(url, "SELECT correlation_id::text, traceparent FROM pipeline.jobs")
    assert len(gateway.heard) > 3 and set(gateway.heard) == {job}  # every request carries the job's (10 §9)


def test_the_sweep_fails_a_version_whose_job_died_before_its_first_step_and_none_whose_job_was_cancelled(
    client: TestClient, url: str
) -> None:
    body = register(client, "a", b"one").json()
    register(client, "a", b"two")  # the current version, whose state the document keeps
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'cancelled', finished_at = now()")
        assert sweep(url) == 0  # an operator's cancel is not a final failure (IM-28)
        failure = '{"code": "lease_lost", "message": "m", "retryable": true}'  # leases lost until no attempt was left
        admin.execute(
            "UPDATE pipeline.jobs SET status = 'dead', attempt = 3,"
            " error = jsonb_build_object('correlation_id', correlation_id) || %s::jsonb"
            " WHERE enqueue_seq = (SELECT min(enqueue_seq) FROM pipeline.jobs)",
            (failure,),
        )
    assert sweep(url) == 1
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    assert document["state"] == "registered"
    assert [(v["state"], v["stage"], (v["error"] or {}).get("code")) for v in document["versions"]] == [
        ("failed", "fetch", "lease_lost"),
        ("registered", None, None),
    ]


def test_the_sweep_leaves_a_version_retried_after_it_read_the_dead_jobs(
    client: TestClient, url: str, blobs: Path
) -> None:
    body = register(client, "a", TEXT.encode()).json()
    gateway = Gateway()
    gateway.failures.append(error(403, "forbidden", False))
    assert run(url, blobs, gateway) and job_state(url) == [("dead", 1)]
    retry = [  # the ingestion API's retry, holding the document's row while the sweep waits for it
        f"SELECT FROM ingestion.documents WHERE document_id = '{body['document_id']}' FOR UPDATE",
        "UPDATE ingestion.document_versions SET state = 'registered', stage = NULL, error = NULL",
        "SELECT pipeline.retry_job(job_id) FROM pipeline.jobs",
    ]
    assert held(url, retry, lambda: sweep(url)) == [0]
    assert run(url, blobs, gateway)
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "ready"


def test_a_version_that_stops_being_current_before_a_step_is_superseded_there(
    client: TestClient, url: str, blobs: Path
) -> None:
    body = register(client, "a", b"one").json()
    # the new version's registration holds the document's row until the job waits for it before its first step
    assert held(url, NEW_VERSION, lambda: run(url, blobs, Gateway())) == [True]
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    assert (document["state"], [v["state"] for v in document["versions"]]) == (
        "registered",
        ["superseded", "registered"],
    )
    assert rows(url, "SELECT count(*) FROM ingestion.chunks") == [(0,)] and job_state(url)[0] == ("succeeded", 1)


def test_a_version_that_stops_being_current_while_it_is_embedded_is_superseded_at_finish(
    client: TestClient, url: str, blobs: Path
) -> None:
    body = register(client, "a", b"one").json()
    registration = connect(url)
    registration.autocommit = False

    def register_meanwhile() -> None:
        """During the embed step, a new version whose registration commits once the worker waits for the document."""
        for statement in NEW_VERSION:
            registration.execute(statement)
        committer.start()

    def commit_when_waited() -> None:
        waiting = (
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
        )
        with connect(url) as watcher:
            until(lambda: watcher.execute(waiting).fetchone() == (1,))
        registration.commit()

    committer = threading.Thread(target=commit_when_waited)
    gateway = Gateway()
    gateway.during = register_meanwhile
    with registration:
        assert run(url, blobs, gateway)
        committer.join()
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    assert (document["state"], [v["state"] for v in document["versions"]]) == (
        "registered",
        ["superseded", "registered"],
    )
    assert job_state(url)[0] == ("succeeded", 1)
    assert [e for e in logged_events(url) if e["event_type"] == worker.READY] == []


def test_a_request_holds_at_most_the_routes_max_batch_texts(client: TestClient, url: str, blobs: Path) -> None:
    register(client, "a", TEXT.encode())
    gateway = Gateway()
    gateway.route["max_batch"] = 1  # below the worker's texts a request (08 §7)
    assert run(url, blobs, gateway)
    assert {len(texts) for texts in gateway.requests} == {1}


def test_a_document_without_text_is_ready_with_no_chunks(client: TestClient, url: str, blobs: Path) -> None:
    body = register(client, "a", b" \n").json()
    assert run(url, blobs, Gateway())
    [version] = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["versions"]
    assert (version["state"], version["chunk_count"]) == ("ready", 0)
