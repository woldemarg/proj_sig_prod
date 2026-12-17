"""The API: a dataset's way from its title to its files' states, and what each request is refused for."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ig_datasets import api, worker
from ig_datasets.store import Datasets

MOST = 1000  # bytes a file


@pytest.fixture
def datasets(tmp_path: Path) -> Datasets:
    return Datasets(tmp_path)


@pytest.fixture
def client(datasets: Datasets) -> TestClient:
    return TestClient(api.create(datasets, MOST), headers={"X-User-Id": "someone", "X-User-Roles": "curator"})


def made(client: TestClient, **files: bytes) -> str:
    """A dataset of `files`, whose names have `_` for the dot: its path."""
    answer = client.post("/v1/datasets", json={"title": " Field notes "})
    assert answer.status_code == 201
    path = f"/v1/datasets/{answer.json()['dataset_id']}"
    for name, data in files.items():
        assert add(client, path, name.replace("_", "."), data).status_code == 201
    return path


def add(client: TestClient, path: str, name: str, data: bytes) -> Any:
    return client.post(f"{path}/files", files={"file": (name, data)})


def refusal(answer: Any) -> tuple[int, str]:
    assert answer.json()["error"]["correlation_id"] == answer.headers["X-Correlation-Id"]
    return answer.status_code, answer.json()["error"]["code"]


def test_a_dataset_from_its_title_to_its_files_states(client: TestClient, datasets: Datasets) -> None:
    path = made(client, good_txt=b"Twelve units arrived.", bad_txt=b"\xff\xfe")
    assert client.get(path).json()["state"] == "draft"
    started = client.post(f"{path}:process")
    assert (started.status_code, started.json()["state"], started.json()["files"]) == (202, "processing", {"queued": 2})
    while worker.step(datasets):
        pass
    detail = client.get(path).json()
    assert (detail["title"], detail["state"]) == ("Field notes", "processed")
    assert detail["files"] == [
        {"name": "good.txt", "size": 21, "state": "ready", "reason": None},
        {"name": "bad.txt", "size": 2, "state": "failed", "reason": "the file is not UTF-8 text"},
    ]
    [listed] = client.get("/v1/datasets").json()["items"]
    assert (listed["title"], listed["files"]) == ("Field notes", {"ready": 1, "failed": 1})


def test_the_list_gives_the_newest_dataset_first(client: TestClient) -> None:
    paths = [made(client), made(client)]
    listed = client.get("/v1/datasets").json()["items"]
    assert [f"/v1/datasets/{item['dataset_id']}" for item in listed] == paths[::-1]


def test_a_dataset_refuses_what_its_state_does_not_allow(client: TestClient) -> None:
    path = made(client)
    assert refusal(client.post(f"{path}:process")) == (409, "conflict")  # no file
    assert add(client, path, "a.txt", b"a").status_code == 201
    assert refusal(add(client, path, "a.txt", b"b")) == (409, "conflict")  # the name is taken
    assert client.post(f"{path}:process").status_code == 202
    assert refusal(add(client, path, "b.txt", b"b")) == (409, "conflict")  # it takes no more files
    assert refusal(client.post(f"{path}:process")) == (409, "conflict")  # it is being processed


def test_a_file_that_is_empty_too_large_or_badly_named_is_refused(client: TestClient) -> None:
    path = made(client)
    assert refusal(add(client, path, "a.txt", b"")) == (400, "invalid_request")
    assert refusal(add(client, path, ".hidden", b"a")) == (400, "invalid_request")
    assert refusal(add(client, path, "a.txt", b"a" * (MOST + 1))) == (413, "payload_too_large")
    assert refusal(add(client, path, "a.txt", b"a" * (MOST + api.FORM_BYTES))) == (413, "payload_too_large")
    assert refusal(client.post(f"{path}/files")) == (400, "invalid_request")
    assert add(client, path, "a.txt", b"a" * MOST).status_code == 201


def test_a_dataset_that_is_not_there_or_not_named_as_one(client: TestClient) -> None:
    unknown = f"/v1/datasets/{uuid.uuid4()}"
    assert refusal(client.get(unknown)) == (404, "not_found")
    assert refusal(client.post(f"{unknown}:process")) == (404, "not_found")
    assert refusal(add(client, unknown, "a.txt", b"a")) == (404, "not_found")
    assert refusal(client.get("/v1/datasets/..%2F..%2Fetc")) == (404, "not_found")
    assert refusal(client.get("/v1/datasets/notes")) == (400, "invalid_request")
    assert refusal(client.post("/v1/datasets", json={"title": "  "})) == (400, "invalid_request")


def test_a_processed_dataset_is_queued_for_its_corpus(client: TestClient, datasets: Datasets) -> None:
    path, operator = made(client, a_txt=b"a"), {"X-User-Roles": "operator"}
    corpus = {"corpus_id": "field-notes"}
    assert refusal(client.post(f"{path}:build", json=corpus, headers=operator)) == (409, "conflict")  # not processed
    client.post(f"{path}:process")
    worker.step(datasets)
    assert client.get(path).json()["build"] is None
    assert refusal(client.post(f"{path}:build", json=corpus)) == (403, "forbidden")  # a curator seals no batch
    for wrong in ({"corpus_id": "../notes"}, {}):
        assert refusal(client.post(f"{path}:build", json=wrong, headers=operator)) == (400, "invalid_request")
    queued = client.post(f"{path}:build", json=corpus, headers=operator)
    expected = {"corpus_id": "field-notes", "state": "queued", "reason": None}
    assert (queued.status_code, queued.json()["build"]) == (202, expected)
    assert client.get(path).json()["build"] == client.get("/v1/datasets").json()["items"][0]["build"] == expected


def test_the_roles_are_those_of_the_stack(client: TestClient) -> None:
    path = made(client, a_txt=b"a")
    reader = {"X-User-Roles": "reader"}
    assert client.get("/v1/datasets", headers=reader).status_code == 200
    assert client.get(path, headers=reader).status_code == 200
    assert refusal(client.post("/v1/datasets", json={"title": "x"}, headers=reader)) == (403, "forbidden")
    assert refusal(client.post(f"{path}:process", headers=reader)) == (403, "forbidden")
    assert refusal(client.get(path, headers={"X-User-Id": ""})) == (401, "unauthenticated")
    assert client.post(f"{path}:process", headers={"X-User-Roles": "admin"}).status_code == 202


def test_health_needs_no_identity(client: TestClient) -> None:
    assert client.get("/health", headers={"X-User-Id": ""}).json() == {"status": "ok"}
