"""`DELETE` of a document (02 §7.4, ING-11; PL-35; plan WP4.7) on a real PostgreSQL: through the ingestion API, its
worker against a fake gateway, the seal, and the entity and structural layers that follow it.

Corpus `c` binds a chunking and an embedding profile the worker applies; the first test also binds the entity
service's `stub` extractor, the `exact` resolution and a structural profile, so that each seal is extracted, resolved
and built.
"""

import uuid
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from entitytest import bound, links, settle
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE
from ig_ingestion import api, worker
from ingestiontest import (
    CURATOR,
    DOCUMENTS,
    NEW_VERSION,
    OPERATOR,
    READER,
    ROUTED,
    SPLITTING,
    TEXT,
    Gateway,
    register,
    run,
    sweep,
)
from pgtest import connect, held, needs_database, role_url, rows
from pipelinetest import bind, logged_events

pytestmark = needs_database
SEAL = "/v1/corpora/c/batches:seal"
JOBS = """
SELECT status, attempt, lease_expires_at FROM pipeline.jobs WHERE input->>'document_id' = %s ORDER BY enqueue_seq
"""
CHUNKS = "SELECT chunk_id FROM ingestion.chunks WHERE document_id = %s"
DEGREES = "SELECT entity_id, mention_degree, name_degree FROM graph.entity_nodes WHERE corpus_id = 'c'"
HELD = "SELECT chunk_id, entity_id, link_type FROM graph.chunk_entities WHERE corpus_id = 'c'"
LEXICAL = "SELECT * FROM ingestion_api.lexical_search_v1('c', %s, 100)"


@pytest.fixture
def client(url: str, blobs: Path) -> Iterator[TestClient]:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with TestClient(app) as client:
        yield client


def error(response: Any) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


def delete(client: TestClient, document: str) -> None:
    answer = client.delete(f"{DOCUMENTS}/{document}", headers=CURATOR)
    assert answer.status_code == 202, answer.text


def states(client: TestClient, document: str) -> tuple[str, list[str]]:
    """The document's state and its versions'."""
    found = client.get(f"{DOCUMENTS}/{document}", headers=READER).json()
    return found["state"], [v["state"] for v in found["versions"]]


def processed(url: str, blobs: Path) -> None:
    gateway = Gateway()
    while run(url, blobs, gateway):
        pass


def dense(url: str, vector: str) -> set[int]:
    return {chunk for (chunk,) in rows(url, "SELECT chunk_id FROM ingestion_api.dense_search_v1('c', %s, 100)", vector)}


def last_batch(client: TestClient) -> tuple[int, int, int]:
    *_, batch = client.get("/v1/corpora/c/batches", headers=READER).json()["items"]
    return batch["chunks_added"], batch["chunks_retired"], batch["documents"]


def test_a_deleted_document_s_chunks_retire_at_the_next_seal_with_exactly_their_links(
    client: TestClient, url: str, blobs: Path
) -> None:
    bound(url, structural=ABSOLUTE)
    texts = {"a": "Ada Ito met Bo Lund.", "b": "Bo Lund saw Cy Dee.", "c": "Ada Ito and Cy Dee."}
    ids = {name: register(client, name, text.encode()).json()["document_id"] for name, text in texts.items()}
    processed(url, blobs)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 1
    settle(url)
    gone = {chunk for (chunk,) in rows(url, CHUNKS, ids["a"])}
    before, degrees = links(url), {entity: (m, n) for entity, m, n in rows(url, DEGREES)}
    lost = Counter((entity, kind) for chunk, entity, kind in before if chunk in gone)
    assert gone and lost
    [(vector,)] = rows(url, "SELECT vector::text FROM ingestion.chunk_vectors WHERE chunk_id = %s", min(gone))
    assert gone <= {chunk for chunk, _ in rows(url, LEXICAL, texts["a"])} and gone <= dense(url, vector)
    delete(client, ids["a"])
    delete(client, ids["a"])  # a repeat answers 202 again and changes nothing
    assert states(client, ids["a"]) == ("deleted", ["deleted"])
    listed = client.get(DOCUMENTS, params={"state": "deleted"}, headers=READER).json()["items"]
    assert [d["document_id"] for d in listed] == [ids["a"]]
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 2
    assert last_batch(client) == (0, len(gone), 0)
    settle(url)
    after = links(url)
    assert after == {link for link in before if link[0] not in gone}  # exactly the deleted chunks' links
    assert set(rows(url, HELD)) == after
    now = {entity: (m, n) for entity, m, n in rows(url, DEGREES)}
    assert now == {e: (m - lost[e, "mention"], n - lost[e, "name"]) for e, (m, n) in degrees.items()}
    for question in texts.values():  # search finds the other documents' chunks, none of the deleted one's
        found = {chunk for chunk, _ in rows(url, LEXICAL, question)}
        assert found and not found & gone
    assert dense(url, vector) and not dense(url, vector) & gone
    assert client.post(SEAL, headers=OPERATOR).status_code == 204  # nothing is left to retire


@pytest.mark.parametrize("step", ["parse", "embed"])
def test_a_version_deleted_while_its_job_runs_is_never_sealed_and_its_job_ends_cancelled(
    client: TestClient, url: str, blobs: Path, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """Deleted while the worker parses it (no chunk is written after) or embeds its chunks (the finish is refused)."""
    document = register(client, "a", TEXT.encode()).json()["document_id"]
    gateway = Gateway()
    parse = worker._parse

    def parsed(data: bytes) -> str:
        delete(client, document)
        return parse(data)

    def deleted() -> None:
        delete(client, document)

    if step == "parse":
        monkeypatch.setattr(worker, "_parse", parsed)
    else:
        gateway.during = deleted
    assert run(url, blobs, gateway)  # claimed, and stopped
    assert rows(url, JOBS, document) == [("cancelled", 1, None)]  # by the deletion, not by an expired lease
    assert not run(url, blobs, gateway)  # and never claimed again
    assert states(client, document) == ("deleted", ["deleted"])
    assert rows(url, "SELECT stage FROM ingestion.document_versions") == [(None,)]  # no longer processed
    assert (rows(url, CHUNKS, document) == []) == (step == "parse")
    assert [e for e in logged_events(url) if e["event_type"] == worker.READY] == []
    assert client.post(SEAL, headers=OPERATOR).status_code == 204  # nothing of it is ever sealed


def test_a_version_deleted_before_its_job_is_claimed_is_never_processed(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", TEXT.encode()).json()["document_id"]
    delete(client, document)
    assert rows(url, JOBS, document) == [("cancelled", 0, None)]
    assert not run(url, blobs, Gateway())
    assert states(client, document) == ("deleted", ["deleted"])


def test_a_document_with_a_sealed_version_and_a_newer_one_in_flight_is_deleted_whole(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", b"one two three").json()["document_id"]
    processed(url, blobs)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 1
    assert register(client, "a", TEXT.encode()).json()["document_version"] == 2
    gateway = Gateway()
    gateway.during = lambda: delete(client, document)  # once version 2 is chunked, while it is embedded
    assert run(url, blobs, gateway)
    assert states(client, document) == ("deleted", ["deleted", "deleted"])
    assert [status for status, *_ in rows(url, JOBS, document)] == ["succeeded", "cancelled"]
    assert not run(url, blobs, gateway)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 2
    assert last_batch(client) == (0, 1, 0)  # the older version's chunk retires; nothing of the newer one is sealed
    chunks = "SELECT document_version, batch_seq, retired_batch_seq FROM ingestion.chunks WHERE document_id = %s"
    older, *newer = rows(url, chunks + " ORDER BY document_version", document)
    assert older == (1, 1, 2) and newer and set(newer) == {(2, None, None)}


def test_a_deleted_version_s_chunks_retire_at_the_next_seal_also_under_a_version_registered_after(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", b"one two three").json()["document_id"]
    processed(url, blobs)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 1
    delete(client, document)
    assert register(client, "a", b"four five six").json()["document_version"] == 2  # the document comes back
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 2
    assert last_batch(client) == (0, 1, 0)  # before the new version is processed
    processed(url, blobs)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 3
    assert last_batch(client) == (1, 0, 1)
    assert states(client, document) == ("ready", ["deleted", "ready"])


def test_a_sealed_version_retires_when_its_successor_is_deleted_before_its_own_seal(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", b"one two three").json()["document_id"]
    processed(url, blobs)
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 1
    register(client, "a", b"four five six")
    processed(url, blobs)  # ready, not sealed: version 1's chunk is still current
    delete(client, document)
    assert states(client, document) == ("deleted", ["superseded", "deleted"])
    assert client.post(SEAL, headers=OPERATOR).json()["batch_seq"] == 2
    assert last_batch(client) == (0, 1, 0)


def test_a_ready_version_deleted_before_its_seal_is_never_sealed(client: TestClient, url: str, blobs: Path) -> None:
    document = register(client, "a", b"one two three").json()["document_id"]
    processed(url, blobs)
    delete(client, document)
    assert client.post(SEAL, headers=OPERATOR).status_code == 204
    assert rows(url, "SELECT batch_seq FROM ingestion.chunks") == [(None,)]


def test_a_finish_leaves_a_deleted_version_deleted_even_if_its_job_was_not_cancelled(
    client: TestClient, url: str, blobs: Path
) -> None:
    """02 §7.4: the worker re-checks its version under the document's lock and stops when it finds it deleted; here
    without the refusal of its completion that the cancel of its job brings."""
    document = register(client, "a", TEXT.encode()).json()["document_id"]

    def deleted_alone() -> None:
        with connect(url) as admin:
            admin.execute("UPDATE ingestion.document_versions SET state = 'deleted', stage = NULL")

    gateway = Gateway()
    gateway.during = deleted_alone
    assert run(url, blobs, gateway)
    assert states(client, document) == ("deleted", ["deleted"])
    assert rows(url, JOBS, document) == [("succeeded", 1, None)]  # completed without its event
    assert [e for e in logged_events(url) if e["event_type"] == worker.READY] == []


def test_a_deletion_waits_for_a_concurrent_writer_of_the_document_and_deletes_what_it_wrote(
    client: TestClient, url: str, blobs: Path
) -> None:
    document = register(client, "a", b"one").json()["document_id"]
    processed(url, blobs)
    # a registration of the next version holds the document's row until the deletion waits for it
    deletion = lambda: client.delete(f"{DOCUMENTS}/{document}", headers=CURATOR).status_code  # noqa: E731
    assert held(url, NEW_VERSION, deletion) == [202]
    assert states(client, document) == ("deleted", ["deleted", "deleted"])


def test_a_failed_version_s_dead_job_is_cancelled_and_a_duplicate_or_an_unknown_document_is_refused(
    client: TestClient, url: str
) -> None:
    document = register(client, "a", b"same").json()["document_id"]
    duplicate = register(client, "b", b"same").json()
    assert duplicate["state"] == "duplicate"
    assert error(client.delete(f"{DOCUMENTS}/{duplicate['document_id']}", headers=CURATOR)) == (409, "conflict")
    assert error(client.delete(f"{DOCUMENTS}/{uuid.uuid4()}", headers=CURATOR)) == (404, "not_found")
    with connect(url) as admin:  # another corpus does not hold the document
        admin.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 't')")
    assert error(client.delete(f"/v1/corpora/d/documents/{document}", headers=CURATOR)) == (404, "not_found")
    with connect(url) as admin:  # the job died and the sweep failed the version, as the worker leaves them
        admin.execute("UPDATE pipeline.jobs SET status = 'dead', finished_at = now(), lease_expires_at = NULL")
    assert sweep(url) == 1
    assert states(client, document) == ("failed", ["failed"])
    delete(client, document)
    delete(client, document)
    assert states(client, document) == ("deleted", ["deleted"])
    assert [status for status, *_ in rows(url, JOBS, document)] == ["cancelled"]
    retried = client.post(f"{DOCUMENTS}/{document}:retry", headers=CURATOR)
    assert error(retried) == (409, "conflict")  # a deleted version has no job to retry
    assert states(client, duplicate["document_id"]) == ("duplicate", ["duplicate"])
