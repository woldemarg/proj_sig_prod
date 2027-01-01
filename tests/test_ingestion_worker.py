"""`ingestion.process_document` and the sweep of failed versions on a real PostgreSQL (02 §7.2, §10 criteria 2–6).

Documents are registered through the ingestion API; the worker runs as role `ingestion` against a fake gateway that
checks its caller, validates every embeddings request against the gateway's contract and answers a unit vector a text.
"""

import hashlib
import json
import logging
import math
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from ig_common.worker import LeaseLost, Task
from ig_ingestion import api, sealing, splitter, worker
from ig_ingestion.worker import RoutesReady
from ingestiontest import (
    CURATOR,
    DOCUMENTS,
    MODEL,
    NEW_VERSION,
    OPERATOR,
    PER_REQUEST,
    READER,
    ROUTED,
    SPLITTING,
    TEXT,
    TRACEPARENT,
    Gateway,
    client_of,
    embedded,
    register,
    run,
    sweep,
)
from pgtest import connect, held, needs_database, role_url, rows
from pipelinetest import bind, logged_events, until

pytestmark = needs_database


def error(status: int, code: str, retryable: bool) -> httpx.Response:
    """The gateway's answer with an error of the error model (10 §7)."""
    body = {"code": code, "message": "m", "retryable": retryable, "correlation_id": str(uuid.uuid4())}
    return httpx.Response(status, json={"error": body})


def pieces() -> list[tuple[str, int]]:
    """The chunks of the sample text and their starts, as the bound profile splits it."""
    text = TEXT.removeprefix("\ufeff").replace("\r\n", "\n")
    return splitter.split(text, SPLITTING["chunk_size"], SPLITTING["chunk_overlap"], SPLITTING["separators"])


def chunk_texts() -> list[str]:
    return [piece for piece, _ in pieces()]


@pytest.fixture
def client(url: str, blobs: Path) -> Iterator[TestClient]:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain", "text/markdown"}, 400)
    with TestClient(app) as client:
        yield client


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
    expected = pieces()
    assert len(expected) > 2 * PER_REQUEST
    chunks = rows(
        url,
        "SELECT ordinal, c.text, c.char_start, c.char_end, c.section_id = s.section_id, s.text = %s, vector::real[]"
        " FROM ingestion.chunks c JOIN ingestion.sections s USING (section_id) JOIN ingestion.chunk_vectors"
        " USING (corpus_id, chunk_id) ORDER BY ordinal",
        text,
    )
    assert [row[:6] for row in chunks] == [(i, t, s, s + len(t), True, True) for i, (t, s) in enumerate(expected)]
    stored, sent = [x for row in chunks for x in row[6]], [x for t, _ in expected for x in embedded(t)]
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
    ready = RoutesReady(role_url(url, "ingestion"), client_of(other))
    assert not ready()  # criterion 6 of 02 §10
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400, ready)
    with TestClient(app) as process:
        assert process.get("/ready").status_code == 503
        other.route["model"] = MODEL
        other.ready = False  # the route is reported, but the gateway's probe of it has not passed (08 §7, rule 1)
        assert process.get("/ready").status_code == 503
        other.ready = True
        assert process.get("/ready").status_code == 200
        other.route["model"] = "provider/model-b"
        assert process.get("/ready").status_code == 200  # held until a job finds the route away; each job checks again


def test_with_no_profile_it_embeds_under_bound_the_worker_is_ready_while_the_gateway_answers(url: str) -> None:
    gateway = Gateway()
    gateway.route["model"] = "provider/model-b"  # the route reports no profile of this test
    ready = RoutesReady(role_url(url, "ingestion"), client_of(gateway))
    gateway.down = 1
    assert not ready()  # the gateway does not answer
    gateway.ready = False
    assert not ready()  # it answers, and is not ready
    gateway.ready = True
    assert ready()  # nothing bound to compare with
    journal = bind(
        url, chunking=SPLITTING, embedding=ROUTED | {"centring": "running_mean"}
    )  # the journal import's: never embedded under
    assert ready()
    with connect(url, "coordinator") as conn:  # criterion 6 of 02 §10: a profile bound later is checked
        register = "SELECT pipeline.register_profile('embedding', 'w', %s::jsonb)"
        [(profile,)] = conn.execute(register, (json.dumps(ROUTED),)).fetchall()
        rebind = "UPDATE pipeline.corpus_profiles SET profile_id = %s WHERE profile_id = %s"
        conn.execute(rebind, (profile, journal["embedding"]))
    assert not ready()
    gateway.route["model"] = MODEL
    assert ready()


def test_a_bound_profile_without_prefixes_matches_a_route_without_them(url: str) -> None:
    bind(
        url,
        chunking=SPLITTING,
        embedding={name: value for name, value in ROUTED.items() if not name.endswith("_prefix")},
    )
    assert RoutesReady(role_url(url, "ingestion"), client_of(Gateway()))()


def test_a_failing_check_is_logged_once_for_each_reason_and_names_the_route(
    url: str, caplog: pytest.LogCaptureFixture
) -> None:
    gateway = Gateway()
    gateway.route["model"] = "provider/model-b"  # the route reports no profile bound here
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    ready = RoutesReady(role_url(url, "ingestion"), client_of(gateway))
    with caplog.at_level(logging.WARNING, logger="ig_ingestion"):
        assert not ready() and not ready()  # one reason at every poll: one line (PL-132)
        gateway.down = 1
        assert not ready()  # another reason: a line of its own
        gateway.route["model"] = MODEL
        assert ready()
        ready.passed, gateway.down = False, 1  # as after a job that found the gateway away
        assert not ready()  # the same reason after a pass: logged again
    reasons = [record.getMessage() for record in caplog.records]
    assert f"route {ROUTED['route']} does not report the embedding profile" in reasons[0]
    assert len(reasons) == 3 and reasons[0] != reasons[1] == reasons[2]


FAILURES: dict[str, tuple[str, str, dict[str, Any]]] = {  # case: stage, code, what differs from a clean run
    "not utf-8": ("parse", "content_rejected", {"content": b"\xff\xfe not text"}),
    "a NUL character": ("parse", "content_rejected", {"content": b"one\x00two"}),
    "blob changed": ("fetch", "content_rejected", {"blob": b"other bytes"}),
    "blob missing": ("fetch", "not_found", {"blob": None}),
    "another model": ("embed", "profile_mismatch", {"route": {"model": "provider/model-b"}}),
    "route not normalised": ("embed", "profile_mismatch", {"route": {"normalize": False}}),
    "another passage prefix": ("embed", "profile_mismatch", {"route": {"passage_prefix": "passage: "}}),
    "vectors of another dimension": ("embed", "profile_mismatch", {"vector": lambda text: embedded(text)[1:]}),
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
    gateway.vector = given.get("vector", embedded)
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
    bind(
        url, chunking=SPLITTING, embedding=ROUTED | {"centring": "running_mean"}
    )  # the journal import's profile (02 §3.2)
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


def test_a_request_the_provider_refuses_is_halved_and_its_document_is_ready(
    client: TestClient, url: str, blobs: Path
) -> None:
    body = register(client, "a", TEXT.encode()).json()
    texts, gateway = chunk_texts(), Gateway()
    gateway.refuses = lambda sent: {*texts[:2]} <= {*sent}  # the two together, and neither alone
    assert run(url, blobs, gateway)
    assert job_state(url) == [("succeeded", 1)]
    assert gateway.refused == [texts[:2]]
    # the text that says nothing, once; then the halves, and the other requests whole
    assert gateway.requests[:4] == [["a"], texts[:1], texts[1:2], texts[2:4]]
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "ready"
    assert rows(url, "SELECT count(*) FROM ingestion.chunk_vectors") == [(len(texts),)]


@pytest.mark.parametrize("alone", [[1], [0, 1]])  # of the first request's two chunks
def test_a_chunk_the_provider_refuses_by_itself_fails_its_document_and_is_named(
    client: TestClient, url: str, blobs: Path, alone: list[int]
) -> None:
    body = register(client, "a", TEXT.encode()).json()
    texts, gateway = chunk_texts(), Gateway()
    gateway.refuses = lambda sent: any(texts[n] in sent for n in alone)
    assert run(url, blobs, gateway)
    assert job_state(url) == [("dead", 1)] and sweep(url) == 1
    [version] = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["versions"]
    refused = rows(url, "SELECT chunk_id FROM ingestion.chunks WHERE ordinal = ANY(%s) ORDER BY ordinal", alone)
    named = ", ".join(str(one) for (one,) in refused)
    assert (version["state"], version["stage"], version["error"]["code"]) == ("failed", "embed", "upstream_error")
    assert f"chunk {named} by itself" in version["error"]["message"]
    assert rows(url, "SELECT count(*) FROM ingestion.chunk_vectors") == [(0,)]  # nor the vector of the one beside it
    assert not [e for e in logged_events(url) if e["event_type"] == worker.READY]
    with connect(url, "coordinator") as coordinator:  # the filter's rule mended: the job retried embeds what is missing
        coordinator.execute("SELECT pipeline.retry_job(job_id) FROM pipeline.jobs")
    assert run(url, blobs, Gateway())
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "ready"


def test_a_job_that_is_no_longer_the_workers_asks_no_further_while_a_request_is_halved(
    client: TestClient, url: str, blobs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    register(client, "a", TEXT.encode())
    texts, gateway = chunk_texts(), Gateway()
    gateway.refuses = lambda sent: texts[1] in sent

    def check(task: Task) -> None:  # as the heartbeat finds the lease gone once the first request is refused
        if gateway.refused:
            raise LeaseLost(task.job["job_id"])

    monkeypatch.setattr(Task, "check", check)
    assert run(url, blobs, gateway)
    assert gateway.refused == [texts[:2]] and not gateway.requests  # nor the text that says nothing
    assert rows(url, "SELECT count(*) FROM ingestion.chunk_vectors") == [(0,)]


def test_a_provider_that_refuses_every_text_ends_the_job_after_two_requests(
    client: TestClient, url: str, blobs: Path
) -> None:
    register(client, "a", TEXT.encode())
    texts, gateway = chunk_texts(), Gateway()
    gateway.refuses = lambda sent: True  # as with a wrong key
    assert run(url, blobs, gateway)
    assert gateway.refused == [texts[:2], ["a"]] and not gateway.requests
    assert job_state(url) == [("dead", 1)] and sweep(url) == 1
    assert rows(url, "SELECT stage, error->>'code' FROM ingestion.document_versions") == [("embed", "upstream_error")]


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


@pytest.mark.parametrize("away", ["the backend", "the backend, under a request", "the gateway"])
def test_a_job_that_finds_the_route_away_goes_back_unspent_and_no_job_is_claimed_until_it_is_back(
    client: TestClient, url: str, blobs: Path, away: str
) -> None:  # 02 §7.2 "The route away", §9
    body = register(client, "a", TEXT.encode()).json()
    gateway = Gateway()
    routes = RoutesReady(role_url(url, "ingestion"), client_of(gateway))
    assert routes()  # a good start
    deadline = 0.0  # no try inside the job
    if away == "the backend":  # the gateway cannot reach the embeddings server, and marks its route unprobed
        gateway.failures.append(error(503, "dependency_unavailable", True))
    elif (
        away == "the backend, under a request"
    ):  # it broke off the request, then a try within the deadline finds it gone
        gateway.failures += [error(502, "upstream_error", True), error(503, "dependency_unavailable", True)]
        deadline = 1.0  # two tries, 0.5 s apart; a third would start past it
    else:  # the gateway itself: its client cannot connect, the route check first
        gateway.down = 1
    gateway.ready = False
    assert run(url, blobs, gateway, deadline, routes)  # the step's last failure decides
    assert job_state(url) == [("queued", 0)] and not routes.passed  # back with its try unspent, the readiness cleared
    assert not routes()  # asked again at the next poll: still away, so nothing is claimed
    gateway.ready = True
    assert routes() and run(url, blobs, gateway, routes=routes)
    assert job_state(url) == [("succeeded", 1)] and sweep(url) == 0
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "ready"


@pytest.mark.parametrize(
    "failure",
    [error(504, "upstream_timeout", True), error(502, "upstream_error", True), httpx.ReadTimeout("silent")],
)
def test_a_failure_of_another_kind_spends_a_try_and_keeps_the_readiness(
    client: TestClient, url: str, blobs: Path, failure: httpx.Response | Exception
) -> None:  # 02 §7.2: a time-out or a backend's failure may be the input's, so one document cannot hold the worker
    register(client, "a", TEXT.encode())
    gateway = Gateway()
    routes = RoutesReady(role_url(url, "ingestion"), client_of(gateway))
    assert routes()
    gateway.failures.append(failure)
    assert run(url, blobs, gateway, routes=routes)
    assert job_state(url) == [("queued", 1)] and routes.passed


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


# Automatic sealing (02 §7.3, PL-105): the finish of a document's version seals.
BATCHES = "SELECT batch_seq, chunks_added, documents FROM ingestion.batches ORDER BY batch_seq"
WAITING = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"


def chunks_of(text: str) -> int:
    sizes = SPLITTING["chunk_size"], SPLITTING["chunk_overlap"], SPLITTING["separators"]
    return len(splitter.split(worker._parse(text.encode()), *sizes))


def loaded(client: TestClient, url: str, titles: dict[str, bytes | None]) -> str:
    """A load of `titles` as its job leaves it once every title is fetched: each title's document registered under the
    load's submission and recorded on its row, or the title skipped (no content); its submission."""
    answer = client.post(
        "/v1/corpora/c/submissions:load", json={"label": "l", "titles": list(titles)}, headers=OPERATOR
    )
    submission = answer.json()["submission_id"]
    for ordinal, (title, content) in enumerate(titles.items(), 1):
        document = None if content is None else register(client, title, content, submission_id=submission).json()
        with connect(url, "ingestion") as conn:
            conn.execute(
                "UPDATE ingestion.submission_titles SET document_id = %s, skipped = %s"
                " WHERE submission_id = %s AND ordinal = %s",
                (document and document["document_id"], None if document else "no article", submission, ordinal),
            )
    return submission


def test_a_finish_seals_while_the_pending_chunks_reach_the_cap_and_a_version_above_it_alone(
    client: TestClient, url: str, blobs: Path
) -> None:
    texts = [TEXT.replace("words", f"wor{n}s") for n in range(3)] + [TEXT + " word" * 80]
    k = chunks_of(texts[0])
    assert {chunks_of(text) for text in texts[:3]} == {k} and chunks_of(texts[3]) > 2 * k
    for n, text in enumerate(texts):
        register(client, f"d{n}", text.encode())
    sealed = []
    while run(url, blobs, Gateway(), max_chunks=2 * k):
        sealed.append(rows(url, BATCHES))
    first, second = (1, 2 * k, 2), (2, k, 1)  # the first two reach the cap exactly
    assert sealed == [[], [first], [first], [first, second, (3, chunks_of(texts[3]), 1)]]
    query = "SELECT correlation_id::text, job_id::text FROM pipeline.jobs ORDER BY enqueue_seq"
    jobs = rows(url, query)
    by = [(e["correlation_id"], e["causation_id"]) for e in logged_events(url) if e["event_type"] == sealing.SEALED]
    assert by == [jobs[1], jobs[3], jobs[3]]  # each batch is the chain of the finish that sealed it, and its cause


def test_the_last_document_of_a_load_seals_the_rest_when_it_fails_and_a_plain_submission_does_not(
    client: TestClient, url: str, blobs: Path
) -> None:
    plain = client.post("/v1/corpora/c/submissions", json={"label": "p", "declared_documents": 1}, headers=OPERATOR)
    register(client, "p", b"one two", submission_id=plain.json()["submission_id"])
    assert run(url, blobs, Gateway()) and rows(url, BATCHES) == []  # a submission without titles has no end it sees
    loaded(client, url, {"A": b"three four", "Gone": None, "B": b"five six"})  # a title skipped before the end
    assert run(url, blobs, Gateway()) and rows(url, BATCHES) == []  # B is still to be processed
    refused = Gateway()
    refused.failures.append(error(403, "forbidden", False))
    assert run(url, blobs, refused) and rows(url, BATCHES) == []  # B's job is dead, its version still processing
    assert sweep(url) == 1
    assert rows(url, BATCHES) == [(1, 2, 2)]  # the sweep that failed B sealed the rest: p and A


def test_two_last_documents_finishing_at_once_seal_the_rest_once_each_waiting_for_the_seal_lock_without_its_row(
    client: TestClient, url: str, blobs: Path
) -> None:
    submission = loaded(client, url, {"A": b"one two", "B": b"three four"})
    [(ids,)] = rows(url, "SELECT array_agg(document_id) FROM ingestion.documents WHERE submission_id = %s", submission)
    with ThreadPoolExecutor(2) as pool, connect(url) as holder, holder.transaction():
        holder.execute(f"SELECT pg_advisory_xact_lock({sealing.LOCK})", ("c",))
        finishes = [pool.submit(run, url, blobs, Gateway()) for _ in range(2)]
        assert until(lambda: rows(url, WAITING) == [(2,)])
        # neither holds its document's row while it waits, so a seal that holds the lock may take it (02 §7.3)
        free = "SELECT document_id FROM ingestion.documents WHERE document_id = ANY(%s) FOR UPDATE NOWAIT"
        assert len(rows(url, free, ids)) == 2
    assert all(finish.result() for finish in finishes)
    assert rows(url, BATCHES) == [(1, 2, 2)]  # the second sees the first finished and seals both, once


def test_a_sweep_waits_for_the_seal_lock_without_the_failed_documents_row(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", b"one two").json()["document_id"]
    refused = Gateway()
    refused.failures.append(error(403, "forbidden", False))
    assert run(url, blobs, refused)  # its job dead, its version still processing
    with ThreadPoolExecutor(1) as pool, connect(url) as holder, holder.transaction():
        holder.execute(f"SELECT pg_advisory_xact_lock({sealing.LOCK})", ("c",))
        swept = pool.submit(sweep, url)
        assert until(lambda: rows(url, WAITING) == [(1,)])
        free = "SELECT document_id FROM ingestion.documents WHERE document_id = %s FOR UPDATE NOWAIT"
        assert len(rows(url, free, document)) == 1  # the lock order of a seal (02 §7.3)
    assert swept.result() == 1
