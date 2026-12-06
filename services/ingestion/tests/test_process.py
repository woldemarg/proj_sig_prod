"""The ingestion process (02 §9): the blob store is a directory of this host; the worker's job goes back to the queue
when the server stops (11 §9)."""

from pathlib import Path

import ig_ingestion.__main__ as process
import pytest
from ig_common import settings
from ig_common.settings import SettingsError
from ig_ingestion.__main__ import directory

REQUIRED = {
    "IG_DATABASE_URL": "postgresql://unused",
    "IG_BLOB_STORE_URL": "file:///blobs",
    "IG_LLM_GATEWAY_URL": "http://127.0.0.1:1",
    "IG_SERVICE_TOKEN": "t",
}


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("IG_INGESTION_MAX_UPLOAD_BYTES", "0"),
        ("IG_INGESTION_SEAL_MAX_CHUNKS", "0"),
        ("IG_INGESTION_EMBED_REQUEST_TEXTS", "-2"),
        ("IG_INGESTION_EMBED_DEADLINE_SECONDS", "-1"),
        ("IG_INGESTION_ALLOWED_MEDIA_TYPES", " , "),
    ],
)
def test_a_value_outside_its_bounds_stops_the_process(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=f"{name} is invalid"):
        settings.load(process.Settings, REQUIRED | {name: value})


def test_the_worker_starts_before_the_server_and_releases_its_job_once_the_server_returns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class Worker:
        def __init__(self, *args: object) -> None:
            calls.append("connect")

        def start(self, *args: object, **kwargs: object) -> None:
            calls.append("start")

        def release(self) -> bool:
            calls.append("release")
            return True

    for name, value in (REQUIRED | {"IG_BLOB_STORE_URL": tmp_path.as_uri()}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(process, "Worker", Worker)
    monkeypatch.setattr(process.logs, "configure", lambda service: None)
    monkeypatch.setattr(process.uvicorn, "run", lambda *args, **kwargs: calls.append("serve"))
    process.main()
    assert calls == ["connect", "start", "serve", "release"]


def test_a_file_url_names_a_directory_and_any_other_url_stops_the_process(tmp_path: Path) -> None:
    assert directory(tmp_path.as_uri()) == tmp_path
    assert directory("file://localhost" + tmp_path.as_uri().removeprefix("file://")) == tmp_path
    for url in ("http://host/blobs", "file://other-host/blobs", "/blobs", "s3://bucket/blobs"):
        with pytest.raises(SettingsError, match="IG_BLOB_STORE_URL"):
            directory(url)
