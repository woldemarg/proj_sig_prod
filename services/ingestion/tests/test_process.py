"""The ingestion process (02 §9): the blob store is a directory of this host; the workers' jobs go back to the queue
when the server stops (11 §9)."""

from pathlib import Path
from typing import Any

import httpx
import ig_ingestion.__main__ as process
import pytest
from ig_common import settings
from ig_common.settings import SettingsError
from ig_ingestion import loader, worker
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


def test_the_profile_sets_are_registered_and_both_workers_started_before_the_server_answers_and_released_after(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []
    started: list[tuple[list[str], Any]] = []
    handed: list[tuple[Any, ...]] = []

    class Worker:
        def __init__(self, url: str, producer: str, handlers: dict[str, Any]) -> None:
            calls.append("connect")
            self.conn, self.handlers = object(), list(handlers)

        def start(self, *args: object, **kwargs: object) -> None:
            calls.append("start")
            started.append((self.handlers, kwargs.get("ready")))

        def release(self) -> bool:
            calls.append("release")
            return False

    environ = REQUIRED | {"IG_BLOB_STORE_URL": tmp_path.as_uri(), "IG_INGESTION_HTTP_PORT": "8181"}
    environ |= {"IG_INGESTION_SOURCE_URL": "http://source.test/w/api.php", "IG_INGESTION_SOURCE_USER_AGENT": ""}
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(process, "Worker", Worker)
    monkeypatch.setattr(process, "register", lambda conn, package: calls.append(f"register {package}"))
    monkeypatch.setattr(process.logs, "configure", lambda service: None)
    monkeypatch.setattr(process.uvicorn, "run", lambda *args, **kwargs: calls.append("serve"))
    monkeypatch.setattr(process.loader, "handler", lambda *given, records: handed.append(given) or (lambda task: None))
    process.main()
    # 02 §3.1, before the listener
    assert calls == ["connect", "connect", "register ig_ingestion", "start", "start", "serve", "release", "release"]
    # documents only while the gateway serves the routes (02 §9); a load on a thread of its own, once the service's
    # listener answers (02 §7.7): `loader.Listening`, tested with the loader
    assert [(handlers, given is not None) for handlers, given in started] == [
        ([worker.JOB], True),
        ([loader.JOB], True),
    ]
    [(api, source, url, ready)] = handed
    # the readiness the load's thread waits on is the one a load that finds the API gone clears
    assert (type(ready), ready.api, started[1][1] is ready) == (loader.Listening, api, True)
    # the service's own API over the loopback, as an operator, whose identity the proxy would otherwise set
    assert (api.base_url, api.headers["X-User-Id"], api.headers["X-User-Roles"]) == (
        httpx.URL("http://127.0.0.1:8181"),
        loader.JOB,
        "operator",
    )
    assert (source.headers["User-Agent"], url) == (loader.USER_AGENT, "http://source.test/w/api.php")  # empty: default
    monkeypatch.setenv("IG_INGESTION_SOURCE_USER_AGENT", "agent/2 (a contact)")
    process.main()
    assert handed[1][1].headers["User-Agent"] == "agent/2 (a contact)"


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
