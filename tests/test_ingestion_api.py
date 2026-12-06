"""The ingestion API (02 §6.1) on a real PostgreSQL, as role `ingestion`, through its HTTP interface.

Corpus `c` binds a chunking and an embedding profile. An upload is at most `MAX_UPLOAD` bytes; a seal adds at most
`MAX_CHUNKS` chunks. Every job the API enqueues and every event it appends is validated against its contract.
"""

import functools
import hashlib
import json
import time
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from contracts import validator
from fastapi.testclient import TestClient
from ig_ingestion import api
from ig_ingestion.sealing import SEALED
from pgtest import connect, needs_database, role_url
from pipelinetest import logged_events

pytestmark = needs_database
CURATOR = {"X-User-Id": "curator-1", "X-User-Roles": "curator"}
READER = {"X-User-Id": "reader-1", "X-User-Roles": "reader"}
OPERATOR = {"X-User-Id": "operator-1", "X-User-Roles": "operator"}
CHUNKING = "chunking:p@" + hashlib.sha256(b"{}").hexdigest()[:12]
EMBEDDING = "embedding:p@" + hashlib.sha256(b"{}").hexdigest()[:12]
MAX_UPLOAD = 64
MAX_CHUNKS = 3
DOCUMENTS = "/v1/corpora/c/documents"
TRACEPARENT = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
NEW_VERSION = [  # what registering a second version of the one document writes
    "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state, chunking_profile,"
    " embedding_profile) SELECT document_id, 2, repeat('0', 64), 'registered', chunking_profile, embedding_profile"
    " FROM ingestion.document_versions",
    "UPDATE ingestion.documents SET current_version = 2",
]


def bind(url: str, corpus: str = "c") -> None:
    """Corpus `corpus` binds the chunking profile `CHUNKING` and the embedding profile `EMBEDDING`."""
    with connect(url, "coordinator") as conn:
        for kind, profile in (("chunking", CHUNKING), ("embedding", EMBEDDING)):
            assert conn.execute("SELECT pipeline.register_profile(%s, 'p', '{}')", (kind,)).fetchone() == (profile,)
            bound = "INSERT INTO pipeline.corpus_profiles (corpus_id, kind, profile_id) VALUES (%s, %s, %s)"
            conn.execute(bound, (corpus, kind, profile))


@pytest.fixture
def client(url: str, blobs: Path) -> Iterator[TestClient]:
    bind(url)
    app = api.create(role_url(url, "ingestion"), blobs, MAX_UPLOAD, {"text/plain", "text/markdown"}, MAX_CHUNKS)
    with TestClient(app) as client:
        yield client


def register(
    client: TestClient,
    external_id: str,
    content: bytes,
    headers: dict[str, str] = CURATOR,
    media: str = "text/plain",
    corpus: str = "c",
    **fields: str,
) -> Any:
    data = {"external_id": external_id, "title": f"title {external_id}"} | fields
    files = {"file": ("upload.bin", content, media)}
    return client.post(f"/v1/corpora/{corpus}/documents", data=data, files=files, headers=headers)


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def jobs(url: str) -> list[dict[str, Any]]:
    """The queue in enqueue order, each job validated against the job contract."""
    with connect(url) as conn:
        rows = [
            r for (r,) in conn.execute("SELECT to_jsonb(j) - 'enqueue_seq' FROM pipeline.jobs j ORDER BY enqueue_seq")
        ]
    for row in rows:
        validator("jobs").validate(row)
    return rows


def versions(url: str, external_id: str) -> list[tuple[int, str, str]]:
    """The versions of a document of corpus `c`: number, content hash, state."""
    with connect(url) as conn:
        query = (
            "SELECT document_version, content_hash, v.state FROM ingestion.document_versions v"
            " JOIN ingestion.documents d USING (document_id) WHERE corpus_id = 'c' AND external_id = %s"
            " ORDER BY document_version"
        )
        return conn.execute(query, (external_id,)).fetchall()


def ready(url: str, document_id: str, chunks: int) -> None:
    """Version 1 of the document becomes ready with `chunks` chunks, as the worker leaves it (02 §7.2)."""
    with connect(url, "ingestion") as conn:
        [(section,)] = conn.execute(
            "INSERT INTO ingestion.sections (document_id, document_version, chunking_profile, section_ordinal, text,"
            " char_start, char_end) VALUES (%s, 1, %s, 0, 'text', 0, 4) RETURNING section_id",
            (document_id, CHUNKING),
        ).fetchall()
        for ordinal in range(chunks):
            conn.execute(
                "INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal,"
                " section_id, text, char_start, char_end) VALUES ('c', %s, 1, %s, %s, %s, 'text', 0, 4)",
                (document_id, CHUNKING, ordinal, section),
            )
        conn.execute(
            "UPDATE ingestion.document_versions SET state = 'ready', ready_at = now() WHERE document_id = %s",
            (document_id,),
        )


def failed(url: str, document_id: str) -> None:
    """The document's current version failed at `embed` and its job died, as the worker leaves them (02 §7.2)."""
    reason = '{"code": "upstream_error", "message": "m", "retryable": true}'
    with connect(url) as admin:
        admin.execute(
            "UPDATE pipeline.jobs SET status = 'dead', attempt = 3, finished_at = now(),"
            " error = jsonb_build_object('correlation_id', correlation_id) || %s::jsonb"
            " WHERE input->>'document_id' = %s",
            (reason, document_id),
        )
        failure = "UPDATE ingestion.document_versions SET state = 'failed', stage = 'embed', error = %s"
        admin.execute(failure + " WHERE document_id = %s", (reason, document_id))


def test_every_operation_refuses_a_request_without_the_identity_headers(client: TestClient) -> None:
    ids = {"{corpus_id}": "c", "{document_id}": str(uuid.uuid4()), "{submission_id}": str(uuid.uuid4())}
    operations = [
        (method, functools.reduce(lambda p, name: p.replace(name, ids[name]), ids, path))
        for path, item in client.app.openapi()["paths"].items()
        if path.startswith("/v1/")
        for method in item
    ]
    assert len(operations) == 8
    for method, path in operations:
        assert error(client.request(method, path)) == (401, "unauthenticated"), (method, path)
    assert error(register(client, "a", b"x", headers=READER)) == (403, "forbidden")  # registration needs curator
    assert error(client.post("/v1/corpora/c/batches:seal", headers=CURATOR)) == (403, "forbidden")  # seal: operator
    assert client.get(DOCUMENTS, headers=READER).status_code == 200


def test_an_upload_is_registered_with_its_job_and_its_bytes_are_stored_by_their_hash(
    client: TestClient, url: str, blobs: Path
) -> None:
    content = b"first text\n"
    response = register(client, "a", content, headers=CURATOR | {"traceparent": TRACEPARENT}, metadata='{"k": [1]}')
    assert response.status_code == 202
    body = response.json()
    assert body == {"document_id": body["document_id"], "document_version": 1, "state": "registered"}
    digest = hashlib.sha256(content).hexdigest()
    assert (blobs / digest).read_bytes() == content
    assert [p.name for p in blobs.iterdir()] == [digest]  # no temporary file left
    [job] = jobs(url)
    scope = f"{body['document_id']}:1"
    assert job["job_type"] == "ingestion.process_document" and job["corpus_id"] == "c"
    assert (job["scope"], job["profile_id"], job["ordering_key"], job["status"]) == (
        {"kind": "document_version", "id": scope},
        CHUNKING,
        None,
        "queued",
    )
    assert job["input"] == {
        "document_id": body["document_id"],
        "document_version": 1,
        "chunking_profile": CHUNKING,
        "embedding_profile": EMBEDDING,
    }
    correlation = response.headers["X-Correlation-Id"]
    assert (job["correlation_id"], job["causation_id"], job["traceparent"]) == (correlation, correlation, TRACEPARENT)
    assert job["idempotency_key"] == f"ingestion.process_document|c|document_version:{scope}|{CHUNKING}"
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    assert document | {"registered_at": None} == {
        "document_id": body["document_id"],
        "corpus_id": "c",
        "external_id": "a",
        "title": "title a",
        "media_type": "text/plain",
        "metadata": {"k": [1]},
        "current_version": 1,
        "state": "registered",
        "duplicate_of": None,
        "submission_id": None,
        "registered_at": None,
        "versions": [
            {
                "document_version": 1,
                "content_hash": digest,
                "byte_size": len(content),
                "state": "registered",
                "stage": None,
                "error": None,
                "chunk_count": 0,
                "ready_at": None,
                "sealed_batch_seq": None,
                "retired_batch_seq": None,
            }
        ],
    }
    malformed = register(client, "b", b"other", headers=CURATOR | {"traceparent": "00-zz"})
    assert malformed.status_code == 202 and jobs(url)[1]["traceparent"] is None  # an invalid trace context is dropped


def test_the_same_content_again_changes_nothing_and_answers_200(client: TestClient, url: str, blobs: Path) -> None:
    first = register(client, "a", b"same")
    again = register(client, "a", b"same", title="another title")
    assert (again.status_code, again.json()) == (200, first.json())
    assert len(jobs(url)) == 1 and len(versions(url, "a")) == 1
    document = client.get(f"{DOCUMENTS}/{first.json()['document_id']}", headers=READER).json()
    assert document["title"] == "title a"  # ING-1: nothing of the repeat is kept


def test_new_content_under_a_known_external_id_is_the_next_version_also_back_to_earlier_content(
    client: TestClient, url: str
) -> None:
    first = register(client, "a", b"one").json()
    second = register(client, "a", b"two", title="renamed")
    assert client.get(f"{DOCUMENTS}/{first['document_id']}", headers=READER).json()["title"] == "renamed"
    third = register(client, "a", b"one")
    assert [r.status_code for r in (second, third)] == [202, 202]
    assert {r.json()["document_id"] for r in (second, third)} == {first["document_id"]}
    assert [r.json()["document_version"] for r in (second, third)] == [2, 3]
    one, two = hashlib.sha256(b"one").hexdigest(), hashlib.sha256(b"two").hexdigest()
    assert versions(url, "a") == [(1, one, "registered"), (2, two, "registered"), (3, one, "registered")]
    assert [job["scope"]["id"] for job in jobs(url)] == [f"{first['document_id']}:{n}" for n in (1, 2, 3)]
    document = client.get(f"{DOCUMENTS}/{first['document_id']}", headers=READER).json()
    assert (document["current_version"], document["title"]) == (3, "title a")  # the third registration's title


def test_content_of_another_current_document_is_a_duplicate_of_the_first_and_is_not_processed(
    client: TestClient, url: str
) -> None:
    original = register(client, "a", b"shared").json()
    duplicate = register(client, "b", b"shared")
    assert duplicate.status_code == 202 and duplicate.json()["state"] == "duplicate"
    third = register(client, "c", b"shared").json()
    for body in (duplicate.json(), third):
        document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
        assert (document["state"], document["duplicate_of"]) == ("duplicate", original["document_id"])
        assert document["versions"][0]["state"] == "duplicate"
    assert len(jobs(url)) == 1
    # a failed document is not current: its content registers anew
    failed(url, original["document_id"])
    d = register(client, "d", b"shared").json()
    assert d["state"] == "registered"
    # ING-3 decides a known document: its next version is processed even when another document has its content
    register(client, "e", b"own")
    assert register(client, "e", b"shared").json()["state"] == "registered"
    assert len(jobs(url)) == 4
    # d and e are current with it now: the first by registration time is the original
    later = register(client, "f", b"shared").json()
    assert client.get(f"{DOCUMENTS}/{later['document_id']}", headers=READER).json()["duplicate_of"] == d["document_id"]
    # a duplicate's new content is its next version, processed and a duplicate of nothing
    again = register(client, "b", b"new").json()
    document = client.get(f"{DOCUMENTS}/{again['document_id']}", headers=READER).json()
    assert (again["state"], again["document_version"], document["duplicate_of"]) == ("registered", 2, None)
    # a duplicate whose original took other content is registered anew by the same upload; one whose content is still
    # another document's stays a duplicate
    register(client, "g", b"gone")
    register(client, "h", b"gone")
    register(client, "g", b"moved")
    stranded = register(client, "h", b"gone")
    assert (stranded.status_code, stranded.json()["state"]) == (202, "registered")
    assert stranded.json()["document_version"] == 2 and len(jobs(url)) == 8
    assert register(client, "c", b"shared").status_code == 200


def test_the_error_cases_of_registration(client: TestClient, url: str, blobs: Path) -> None:
    files = {"file": ("upload.bin", b"x", "text/plain")}
    assert error(client.post(DOCUMENTS, data={"external_id": "a", "title": "t"}, headers=CURATOR)) == (
        400,
        "invalid_request",
    )
    assert error(client.post(DOCUMENTS, data={"title": "t"}, files=files, headers=CURATOR)) == (400, "invalid_request")
    invalid = ({"external_id": ""}, {"external_id": "e" * 257}, {"title": "t" * 1001}, {"submission_id": "x"})
    for fields in (*invalid, {"title": ""}, {"title": "t\x00"}, {"external_id": "a\x00"}):
        data = {"external_id": "a", "title": "t"} | fields
        assert error(client.post(DOCUMENTS, data=data, files=files, headers=CURATOR)) == (400, "invalid_request")
    assert register(client, "longest", b"x", title="t" * 1000).status_code == 202
    too_deep = "[" * api.METADATA_BYTES  # within the limit, nested deeper than PostgreSQL's parser goes
    too_big = json.dumps({"k": "v" * 16375}) + " "  # 16 KiB and a byte
    for metadata in ("[1]", "not json", too_big, '{"k": "\\u0000"}', '{"k": NaN}', "{\x00}", too_deep):
        assert error(register(client, "a", b"x", metadata=metadata)) == (400, "invalid_request"), metadata[:20]
    assert register(client, "meta", b"x", metadata=json.dumps({"k": "v" * 16375})).status_code == 202  # 16 KiB
    unknown = str(uuid.uuid4())
    assert error(register(client, "a", b"x", submission_id=unknown)) == (400, "invalid_request")
    assert error(register(client, "a", b"x", media="application/pdf")) == (415, "unsupported_media_type")
    assert error(register(client, "a", b"x", media="text/plain", media_type="text/html")) == (
        415,
        "unsupported_media_type",
    )
    assert register(client, "md", b"# x", media="application/octet-stream", media_type="text/markdown").json()
    assert register(client, "charset", b"y", media="text/plain; charset=utf-8").status_code == 202
    assert error(register(client, "big", b"x" * (MAX_UPLOAD + 1))) == (413, "payload_too_large")
    assert register(client, "limit", b"z" * MAX_UPLOAD).status_code == 202
    assert error(register(client, "empty", b"")) == (400, "invalid_request")  # no content to register (IM-35)
    # refused before it is read: even its media type is not looked at
    whole = {"file": ("upload.bin", b"x" * (MAX_UPLOAD + 2**16 + 1), "application/pdf")}
    assert error(client.post(DOCUMENTS, data={"external_id": "a", "title": "t"}, files=whole, headers=CURATOR)) == (
        413,
        "payload_too_large",
    )
    assert error(register(client, "a", b"x", corpus="none")) == (404, "not_found")
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('unbound', 't')")
    assert error(register(client, "a", b"x", corpus="unbound")) == (409, "conflict")
    with connect(url) as admin:
        documents = admin.execute("SELECT external_id, media_type FROM ingestion.documents ORDER BY external_id")
        assert documents.fetchall() == [
            ("charset", "text/plain"),
            ("limit", "text/plain"),
            ("longest", "text/plain"),
            ("md", "text/markdown"),
            ("meta", "text/plain"),
        ]
    stored = {hashlib.sha256(content).hexdigest() for content in (b"x", b"# x", b"y", b"z" * MAX_UPLOAD)}
    assert {p.name for p in blobs.iterdir()} == stored  # a refused upload stores nothing


def test_a_corpus_alias_resolves_to_its_corpus(client: TestClient, url: str) -> None:
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpus_aliases (alias, corpus_id, switched_by) VALUES ('live', 'c', 'op')")
    body = register(client, "a", b"x", corpus="live").json()
    assert client.get(f"/v1/corpora/live/documents/{body['document_id']}", headers=READER).json()["corpus_id"] == "c"
    assert error(client.get(f"/v1/corpora/none/documents/{body['document_id']}", headers=READER)) == (404, "not_found")
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    other = client.get(f"/v1/corpora/d/documents/{body['document_id']}", headers=READER)
    assert error(other) == (404, "not_found")  # a document of another corpus


def test_a_repeated_idempotency_key_returns_the_first_response_and_another_request_with_it_conflicts(
    client: TestClient, url: str
) -> None:
    key = CURATOR | {"Idempotency-Key": "k-1"}
    first = register(client, "a", b"one", headers=key)
    again = register(client, "a", b"one", headers=key)
    assert (again.status_code, again.json()) == (202, first.json())  # the first status too, not 200
    assert error(register(client, "a", b"two", headers=key)) == (409, "conflict")
    assert error(register(client, "a", b"one", headers=key | {"X-User-Id": "curator-2"})) == (409, "conflict")
    assert len(jobs(url)) == 1 and len(versions(url, "a")) == 1


def test_a_registration_whose_job_cannot_be_enqueued_leaves_no_document(
    client: TestClient, url: str, blobs: Path
) -> None:
    with connect(url) as admin:
        admin.execute("DELETE FROM pipeline.job_type_config WHERE job_type = 'ingestion.process_document'")
    assert error(register(client, "a", b"one")) == (500, "internal_error")
    assert [p.name for p in blobs.iterdir()] == [hashlib.sha256(b"one").hexdigest()]  # it failed after the upload
    with connect(url) as admin:
        assert admin.execute("SELECT count(*) FROM ingestion.document_versions").fetchone() == (0,)
        assert admin.execute("SELECT count(*) FROM ingestion.documents").fetchone() == (0,)


def held(url: str, statements: list[str], *requests: Callable[[], Any]) -> list[Any]:
    """The responses to `requests`, sent together while another transaction has run `statements`. It commits once
    every request waits on a lock, none having finished before."""
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    with ThreadPoolExecutor(len(requests)) as pool, connect(url) as watcher:
        with connect(url) as holder, holder.transaction():
            for statement in statements:
                holder.execute(statement)
            responses = [pool.submit(request) for request in requests]
            deadline = time.monotonic() + 10
            while watcher.execute(waiting).fetchone() != (len(requests),):
                assert time.monotonic() < deadline and not any(r.done() for r in responses)
                time.sleep(0.05)
        return [r.result() for r in responses]


def test_concurrent_registrations_of_one_content_make_one_document_and_one_job(client: TestClient, url: str) -> None:
    lock = "SELECT pg_advisory_xact_lock(hashtext('ingestion.documents'), hashtext('c'))"
    same = [lambda: register(client, "a", b"same")] * 3
    responses = held(url, [lock], *same, lambda: register(client, "b", b"same"))
    assert sorted(r.status_code for r in responses) == [200, 200, 202, 202]  # whichever document came first
    assert len({r.json()["document_id"] for r in responses}) == 2
    assert len(jobs(url)) == 1 and len(versions(url, "a")) == len(versions(url, "b")) == 1


def test_a_failed_version_is_retried_with_its_dead_job_and_any_other_state_conflicts(
    client: TestClient, url: str
) -> None:
    body = register(client, "a", b"one").json()
    retry = f"{DOCUMENTS}/{body['document_id']}:retry"
    assert error(client.post(retry, headers=CURATOR)) == (409, "conflict")  # its job is queued
    failed(url, body["document_id"])
    [version] = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["versions"]
    assert (version["state"], version["stage"], version["error"]["code"]) == ("failed", "embed", "upstream_error")
    with connect(url) as admin:
        for status in ("running", "queued", "succeeded"):
            admin.execute("UPDATE pipeline.jobs SET status = %s", (status,))
            assert error(client.post(retry, headers=CURATOR)) == (409, "conflict"), status  # neither dead nor cancelled
        admin.execute("UPDATE pipeline.jobs SET status = 'dead'")
    [dead] = jobs(url)
    key = CURATOR | {"Idempotency-Key": "r-1"}
    response = client.post(retry, headers=key)
    assert (response.status_code, response.json()) == (202, body)
    [job] = jobs(url)
    assert (job["job_id"], job["status"], job["attempt"]) == (dead["job_id"], "queued", 0)
    document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
    assert (document["state"], document["versions"][0]["state"]) == ("registered", "registered")
    assert (document["versions"][0]["stage"], document["versions"][0]["error"]) == (None, None)
    assert client.post(retry, headers=key).json() == body  # the same key: the first response
    assert error(client.post(retry, headers=CURATOR)) == (409, "conflict")
    assert error(client.post(f"{DOCUMENTS}/{uuid.uuid4()}:retry", headers=CURATOR)) == (404, "not_found")
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    other = f"/v1/corpora/d/documents/{body['document_id']}:retry"
    assert error(client.post(other, headers=CURATOR)) == (404, "not_found")  # a document of another corpus


def test_a_version_whose_job_an_operator_cancelled_is_retried(client: TestClient, url: str) -> None:
    # the cancelled job keeps the version's key, so no new job could be enqueued for it
    cancel = "UPDATE pipeline.jobs SET status = 'cancelled', finished_at = now() WHERE input->>'document_id' = %s"
    for name in ("queued", "dead"):  # cancelled while queued; cancelled once dead, its version failed
        body = register(client, name, name.encode()).json()
        if name == "dead":
            failed(url, body["document_id"])
        with connect(url) as admin:
            admin.execute(cancel, (body["document_id"],))
        response = client.post(f"{DOCUMENTS}/{body['document_id']}:retry", headers=CURATOR)
        assert (response.status_code, response.json()) == (202, body)
        document = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()
        assert (document["state"], document["versions"][0]["state"]) == ("registered", "registered")
    assert [(j["status"], j["attempt"], j["finished_at"]) for j in jobs(url)] == [("queued", 0, None)] * 2


def test_a_retry_needs_a_version_still_waiting_for_its_job(client: TestClient, url: str) -> None:
    body = register(client, "a", b"one").json()
    retry = f"{DOCUMENTS}/{body['document_id']}:retry"
    with connect(url) as admin:
        admin.execute("UPDATE pipeline.jobs SET status = 'cancelled', finished_at = now()")
        for state in ("ready", "duplicate", "superseded", "deleted"):  # a DELETE cancels its version's job (02 §7.4)
            admin.execute("UPDATE ingestion.document_versions SET state = %s", (state,))
            assert error(client.post(retry, headers=CURATOR)) == (409, "conflict"), state
        assert [j["status"] for j in jobs(url)] == ["cancelled"]
        admin.execute("UPDATE ingestion.document_versions SET state = 'processing', stage = 'embed'")
    assert client.post(retry, headers=CURATOR).status_code == 202  # an attempt an operator cancelled while it ran
    assert [(j["status"], j["attempt"]) for j in jobs(url)] == [("queued", 0)]
    [version] = client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["versions"]
    assert (version["state"], version["stage"]) == ("registered", None)


def test_a_retry_answers_for_what_it_finds_after_a_concurrent_change(client: TestClient, url: str) -> None:
    body = register(client, "a", b"one").json()
    failed(url, body["document_id"])
    retry = f"{DOCUMENTS}/{body['document_id']}:retry"
    # an operator cancels the dead job while the retry waits: the retry finds it cancelled and revives it
    cancel = ["UPDATE pipeline.jobs SET status = 'cancelled'"]
    [revived] = held(url, cancel, lambda: client.post(retry, headers=CURATOR))
    assert revived.status_code == 202 and [j["status"] for j in jobs(url)] == ["queued"]
    failed(url, body["document_id"])
    # an operator retries the dead job and a worker claims it while the retry waits: the version stays failed
    claimed = ["UPDATE pipeline.jobs SET status = 'running'"]
    [running] = held(url, claimed, lambda: client.post(retry, headers=CURATOR))
    assert error(running) == (409, "conflict")
    assert client.get(f"{DOCUMENTS}/{body['document_id']}", headers=READER).json()["state"] == "failed"
    # a registration makes a next version while the retry waits: the retry answers for that version
    [registered] = held(url, NEW_VERSION, lambda: client.post(retry, headers=CURATOR))
    assert error(registered) == (409, "conflict")


def test_a_submission_counts_its_documents_by_the_state_of_their_current_version(client: TestClient, url: str) -> None:
    created = client.post("/v1/corpora/c/submissions", json={"label": "s", "declared_documents": 3}, headers=CURATOR)
    assert created.status_code == 201
    submission = created.json()["submission_id"]
    a = register(client, "a", b"one", submission_id=submission).json()
    register(client, "b", b"one", submission_id=submission)
    register(client, "c", b"two")
    ready(url, a["document_id"], 1)
    progress = client.get(f"/v1/corpora/c/submissions/{submission}", headers=READER).json()
    assert progress | {"created_at": None} == {
        "submission_id": submission,
        "corpus_id": "c",
        "label": "s",
        "declared_documents": 3,
        "created_at": None,
        "documents": {"ready": 1, "duplicate": 1},
    }
    register(client, "a", b"three", submission_id=submission)  # version 2, beside the ready version 1
    progress = client.get(f"/v1/corpora/c/submissions/{submission}", headers=READER).json()
    assert progress["documents"] == {"registered": 1, "duplicate": 1}
    assert error(client.get(f"/v1/corpora/c/submissions/{uuid.uuid4()}", headers=READER)) == (404, "not_found")
    for body in ({"label": ""}, {"label": "a\x00b"}, {"label": "s", "declared_documents": 2**31}):
        assert error(client.post("/v1/corpora/c/submissions", json=body, headers=CURATOR)) == (400, "invalid_request")
    raw = CURATOR | {"Content-Type": "application/json"}
    surrogate = client.post("/v1/corpora/c/submissions", content=b'{"label": "\\ud800"}', headers=raw)
    assert error(surrogate) == (400, "invalid_request")
    key = CURATOR | {"Idempotency-Key": "u-1"}
    once = client.post("/v1/corpora/c/submissions", json={"label": "k"}, headers=key)
    assert client.post("/v1/corpora/c/submissions", json={"label": "k"}, headers=key).json() == once.json()
    assert error(client.post("/v1/corpora/c/submissions", json={"label": "j"}, headers=key)) == (409, "conflict")
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    assert error(client.get(f"/v1/corpora/d/submissions/{submission}", headers=READER)) == (404, "not_found")
    bind(url, "d")
    assert error(register(client, "a", b"one", corpus="d", submission_id=submission)) == (400, "invalid_request")


def test_a_document_s_state_is_its_current_version_s_wherever_it_is_read(client: TestClient, url: str) -> None:
    def read() -> tuple[str, list[str], list[tuple[str]]]:
        detail = client.get(f"{DOCUMENTS}/{document}", headers=READER).json()["state"]
        gauges = [line for line in client.get("/metrics").text.splitlines() if line.startswith("ig_ingestion_doc")]
        with connect(url, "graph") as conn:  # a reader of the contract
            return detail, gauges, conn.execute("SELECT state FROM ingestion_api.documents_v1").fetchall()

    document = register(client, "a", b"one").json()["document_id"]
    failed(url, document)  # the version alone is written (IM-36)
    assert read() == ("failed", ['ig_ingestion_documents{state="failed"} 1'], [("failed",)])
    assert register(client, "a", b"two").status_code == 202  # version 2, beside the failed version 1
    assert read() == ("registered", ['ig_ingestion_documents{state="registered"} 1'], [("registered",)])


def test_documents_are_listed_by_state_and_submission_and_paged(client: TestClient, url: str) -> None:
    submission = client.post("/v1/corpora/c/submissions", json={"label": "s"}, headers=CURATOR).json()["submission_id"]
    ids = {name: register(client, name, name.encode(), submission_id=submission).json()["document_id"] for name in "ab"}
    ids["c"] = register(client, "c", b"c").json()["document_id"]
    ready(url, ids["a"], 2)
    first = client.get(DOCUMENTS, params={"limit": 2}, headers=READER).json()
    rest = client.get(DOCUMENTS, params={"limit": 2, "cursor": first["next_cursor"]}, headers=READER).json()
    assert [d["document_id"] for d in first["items"] + rest["items"]] == sorted(ids.values())
    assert (first["next_cursor"], rest["next_cursor"]) == (first["items"][-1]["document_id"], None)

    def listed(**params: str) -> set[str]:
        return {d["external_id"] for d in client.get(DOCUMENTS, params=params, headers=READER).json()["items"]}

    assert listed(state="ready") == {"a"}
    assert listed(submission_id=submission) == {"a", "b"}
    assert listed(state="registered", submission_id=submission) == {"b"}
    assert client.get(f"{DOCUMENTS}/{ids['a']}", headers=READER).json()["versions"][0]["chunk_count"] == 2
    for params in ({"state": "other"}, {"cursor": "x"}, {"limit": "0"}, {"limit": "501"}):
        assert error(client.get(DOCUMENTS, params=params, headers=READER)) == (400, "invalid_request"), params
    assert error(client.get(f"{DOCUMENTS}/{uuid.uuid4()}", headers=READER)) == (404, "not_found")


def test_an_operator_seals_the_pending_chunks_at_most_max_chunks_a_batch_and_reads_the_batches(
    client: TestClient, url: str
) -> None:
    seal = "/v1/corpora/c/batches:seal"
    assert client.post(seal, headers=OPERATOR).status_code == 204  # nothing pending
    nothing = OPERATOR | {"Idempotency-Key": "s-0"}
    assert client.post(seal, headers=nothing).status_code == 204
    a, b = (register(client, name, name.encode()).json()["document_id"] for name in "ab")
    ready(url, a, 2)
    ready(url, b, 2)
    assert client.post(seal, headers=nothing).status_code == 204  # its key's first answer, though chunks are pending
    key = OPERATOR | {"Idempotency-Key": "s-1"}
    first = client.post(seal, headers=key)
    assert first.status_code == 200 and first.json()["batch_seq"] == 1
    assert client.post(seal, headers=key).json() == first.json()  # the same key: the first batch, not the next
    second = client.post(seal, headers=OPERATOR)
    assert second.json()["batch_seq"] == 2  # b waits: both would make four chunks
    assert client.post(seal, headers=OPERATOR).status_code == 204
    events = [e for e in logged_events(url) if e["event_type"] == SEALED]
    correlation = first.headers["X-Correlation-Id"]
    assert (events[0]["correlation_id"], events[0]["causation_id"]) == (correlation, correlation)
    assert [e["payload"]["batch_id"] for e in events] == [first.json()["batch_id"], second.json()["batch_id"]]
    page = client.get("/v1/corpora/c/batches", params={"limit": 1}, headers=READER).json()
    rest = client.get("/v1/corpora/c/batches", params={"cursor": page["next_cursor"]}, headers=READER).json()
    assert page["next_cursor"] == "1" and rest["next_cursor"] is None
    [batch] = page["items"]
    assert batch | {"sealed_at": None} == {
        "batch_id": first.json()["batch_id"],
        "batch_seq": 1,
        "state": "sealed",
        "sealed_at": None,
        "chunks_added": 2,
        "chunks_retired": 0,
        "documents": 1,
    }
    assert [b["batch_seq"] for b in rest["items"]] == [2]
    [version] = client.get(f"{DOCUMENTS}/{a}", headers=READER).json()["versions"]
    assert (version["sealed_batch_seq"], version["retired_batch_seq"]) == (1, None)
    assert error(client.post("/v1/corpora/none/batches:seal", headers=OPERATOR)) == (404, "not_found")


def test_ready_needs_the_migrations_this_release_reads_and_a_writable_blob_store(
    client: TestClient, url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/ready").status_code == 200
    monkeypatch.setattr(api, "SCHEMA_VERSION", 10_000)
    assert error(client.get("/ready")) == (503, "dependency_unavailable")
    monkeypatch.undo()
    not_a_directory = tmp_path / "file"
    not_a_directory.write_bytes(b"")
    app = api.create(role_url(url, "ingestion"), not_a_directory, MAX_UPLOAD, {"text/plain"}, MAX_CHUNKS)
    with TestClient(app) as other:
        assert error(other.get("/ready")) == (503, "dependency_unavailable")
