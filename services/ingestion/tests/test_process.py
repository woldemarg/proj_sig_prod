"""The ingestion process (02 §9): the blob store is a directory of this host; a failed worker loop ends the process."""

import threading
from pathlib import Path
from typing import NoReturn

import psycopg
import pytest
from ig_common.settings import SettingsError
from ig_ingestion import worker
from ig_ingestion.__main__ import directory


def test_a_file_url_names_a_directory_and_any_other_url_stops_the_process(tmp_path: Path) -> None:
    assert directory(tmp_path.as_uri()) == tmp_path
    assert directory("file://localhost" + tmp_path.as_uri().removeprefix("file://")) == tmp_path
    for url in ("http://host/blobs", "file://other-host/blobs", "/blobs", "s3://bucket/blobs"):
        with pytest.raises(SettingsError, match="IG_BLOB_STORE_URL"):
            directory(url)


def test_a_worker_loop_that_fails_ends_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    def refused(*args: object) -> NoReturn:
        raise psycopg.OperationalError("the database refused the connection")

    exits: list[int] = []
    monkeypatch.setattr(worker.os, "_exit", exits.append)
    monkeypatch.setattr(worker, "Worker", refused)
    worker.run("postgresql://", lambda task: None, threading.Event(), 0.01)
    assert exits == [1]
