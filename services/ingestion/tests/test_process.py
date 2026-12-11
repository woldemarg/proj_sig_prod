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
        ("IG_INGESTION_EMBED_DEADLINE_SECONDS", "inf"),  # a job that retries the gateway for ever
        ("IG_INGESTION_HTTP_PORT", "65536"),
        ("IG_INGESTION_ALLOWED_MEDIA_TYPES", " , "),
    ],
)
def test_a_value_outside_its_bounds_stops_the_process(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=f"{name} is invalid"):
        settings.load(process.Settings, REQUIRED | {name: value})


def test_the_profile_sets_are_registered_and_the_worker_started_before_the_server_answers_and_its_job_released_after(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class Worker:
        def __init__(self, *args: object) -> None:
            calls.append("connect")
            self.conn = object()

        def start(self, *args: object, **kwargs: object) -> None:
            calls.append("start")

        def release(self) -> bool:
            calls.append("release")
            return False

    for name, value in (REQUIRED | {"IG_BLOB_STORE_URL": tmp_path.as_uri()}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(process, "Worker", Worker)
    monkeypatch.setattr(process, "register", lambda conn, package: calls.append(f"register {package}"))
    monkeypatch.setattr(process.logs, "configure", lambda service: None)
    monkeypatch.setattr(process.uvicorn, "run", lambda *args, **kwargs: calls.append("serve"))
    process.main()
    assert calls == ["connect", "register ig_ingestion", "start", "serve", "release"]  # 02 §3.1, before the listener


def test_a_database_out_of_reach_at_the_start_ends_the_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    environ = REQUIRED | {
        "IG_BLOB_STORE_URL": tmp_path.as_uri(),
        "IG_DATABASE_URL": "postgresql://127.0.0.1:1/none?connect_timeout=2",
    }
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(process.logs, "configure", lambda service: None)
    with pytest.raises(SystemExit) as stopped:  # so that it is restarted rather than serve without a worker
        process.main()
    assert stopped.value.code == 1 and "the worker stopped" in caplog.messages


def test_a_file_url_names_a_directory_and_any_other_url_stops_the_process(tmp_path: Path) -> None:
    assert directory(tmp_path.as_uri()) == tmp_path
    assert directory("file://localhost" + tmp_path.as_uri().removeprefix("file://")) == tmp_path
    for url in ("http://host/blobs", "file://other-host/blobs", "/blobs", "s3://bucket/blobs"):
        with pytest.raises(SettingsError, match="IG_BLOB_STORE_URL"):
            directory(url)
