"""The entity process (03 §9; PL-28): `python -m ig_entity` loads its model, registers the service's profile set,
serves `/health`, `/ready` and `/metrics` and runs the extractor and the resolver, configured by `IG_*` variables
(11 §4)."""

import contextlib
import json
import os
import subprocess
import sys
from typing import Any

import httpx
import ig_entity.__main__ as entity
import pytest
from entitytest import CONFIGS, bound, document, sealed
from fastapi.testclient import TestClient
from ig_common import settings
from ig_common.worker import Released
from ig_coordinator import scheduler
from ig_entity import extract, mentions
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import until

UNREACHABLE = "postgresql://entity:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port: refused, or a timeout
REGISTERED = "SELECT kind, name FROM pipeline_api.profiles_v1 WHERE kind IN ('extractor', 'resolution') ORDER BY 2"


def test_the_process_ends_with_a_log_line_when_it_cannot_reach_its_database() -> None:
    env = os.environ | {"IG_DATABASE_URL": UNREACHABLE, "IG_ENTITY_HTTP_PORT": "0"}
    result = subprocess.run([sys.executable, "-m", "ig_entity"], env=env, capture_output=True, timeout=60)
    assert result.returncode == 1  # its restart policy starts it again
    lines = [json.loads(line) for line in result.stdout.decode().splitlines()]
    assert all(line["service.name"] == "entity" for line in lines)
    assert any(line["message"] == "the worker did not start" for line in lines)


def test_the_process_ends_when_its_model_does_not_answer_a_sentence(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(texts: list[str], labels: list[str], threshold: float) -> list[Any]:
        raise RuntimeError("no such device")

    monkeypatch.setenv("IG_DATABASE_URL", UNREACHABLE)
    monkeypatch.setattr(entity.extract, "load", lambda *args: broken)
    monkeypatch.setattr(entity.logs, "configure", lambda service: None)
    with pytest.raises(SystemExit) as stopped:
        entity.main()
    assert stopped.value.code == 1 and "no such device" in caplog.text  # before it connects or serves


def test_the_process_holds_the_model_of_the_extractor_profile_named_by_itself_or_by_its_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    [parity] = [p["config"] for p in mentions.PROFILES if p["name"] == "parity"]
    loaded: list[Any] = []

    def load(config: dict[str, Any], device: str, batch_size: int) -> Any:
        loaded.append((config, device, batch_size))
        return lambda texts, labels, threshold: [[] for _ in texts]

    monkeypatch.setattr(entity.extract, "load", load)
    for name in ("parity", parity["models"]["default"]["name"]):
        config = settings.load(entity.Settings, {"IG_DATABASE_URL": "postgresql://unused", "IG_ENTITY_MODEL": name})
        assert list(entity.held(config)) == [entity.extract.key(parity)]
    assert loaded == [(parity, "cpu", 16)] * 2
    config = settings.load(entity.Settings, {"IG_DATABASE_URL": "postgresql://unused", "IG_ENTITY_MODEL": "other"})
    with pytest.raises(ValueError, match="is or uses other"):
        entity.held(config)


def test_the_process_holds_a_remote_server_s_model_when_its_route_is_set_and_the_stub_here(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configs = {p["name"]: p["config"] for p in mentions.PROFILES if p["kind"] == "extractor"}
    served: list[Any] = []

    def load(config: dict[str, Any], device: str, batch_size: int) -> Any:
        assert config == configs["stub"], "a real model loaded beside its server"
        return entity.extract.stub

    monkeypatch.setattr(entity.extract, "Remote", served_by(served))
    monkeypatch.setattr(entity.extract, "load", load)
    route = "http://extractor.test/gliner"
    environment = {"IG_DATABASE_URL": "postgresql://unused", "IG_ENTITY_EXTRACTOR_URL": route}
    environment["IG_ENTITY_EXTRACTOR_KEY"] = "extractor-key"
    held_here = {"IG_ENTITY_MODEL": "multilingual", "IG_ENTITY_BATCH_SIZE": "8"}
    config = settings.load(entity.Settings, environment | held_here)
    assert list(entity.held(config)) == [entity.extract.key(configs["multilingual"])]
    assert served == [(configs["multilingual"], route, 8, "extractor-key")]  # the batch size is the requests in flight
    assert route not in repr(config) and "entity_extractor_url" not in config.model_dump()  # a key to the server
    assert "extractor-key" not in repr(config) and "entity_extractor_key" not in config.model_dump()
    assert list(entity.held(settings.load(entity.Settings, environment))) == [entity.extract.key(configs["stub"])]
    assert len(served) == 1  # the stub runs here whatever the route


def test_a_remote_extractor_s_key_goes_with_every_request_and_without_one_no_credential_does() -> None:
    sent: list[str | None] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers.get("Authorization"))
        return httpx.Response(200, json={"model": "stub", "entities": []})

    for key in ("a-key", ""):
        remote = extract.Remote(CONFIGS["stub"], "http://extractor.test/gliner", 4, httpx.MockTransport(answer), key)
        remote(["Ab Cd."], ["person"], 0.5)
    assert sent == ["Bearer a-key"] * 2 + [None] * 2  # the readiness and the text


@pytest.mark.parametrize("status", [401, 403])
def test_a_key_that_the_remote_server_refuses_stops_the_start_up(status: int) -> None:
    refuse = httpx.MockTransport(lambda _: httpx.Response(status))
    with pytest.raises((Released, httpx.HTTPStatusError), match=f"HTTP {status}"):  # `main` ends on any error
        extract.Remote(CONFIGS["stub"], "http://extractor.test/gliner", 4, refuse, "a-key")


def test_a_text_that_a_filter_before_the_remote_server_refuses_fails_alone_and_the_worker_goes_on() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"model": "stub"}) if request.method == "GET" else httpx.Response(403)

    remote = extract.Remote(CONFIGS["stub"], "http://extractor.test/gliner", 4, httpx.MockTransport(answer))
    with pytest.raises(httpx.HTTPStatusError, match="HTTP 403"):  # `Released` would claim its job again forever
        remote(["Ab Cd."], ["person"], 0.5)
    assert remote.up


def served_by(served: list[Any]) -> type:
    """A remote server's stand-in for `extract.Remote`, which records what it was made with."""

    class Remote:
        def __init__(self, config: dict[str, Any], url: str, in_flight: int, key: str) -> None:
            served.append((config, url, in_flight, key))

        def __call__(self, texts: list[str], labels: list[str], threshold: float) -> list[Any]:
            return [[] for _ in texts]

        def ready(self) -> bool:
            return True

    return Remote


def test_the_extract_worker_claims_only_while_the_remote_server_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[Any] = []

    class Worker:
        def __init__(self, url: str, service: str, handlers: dict[str, Any]) -> None:
            self.conn, self.jobs = None, list(handlers)

        def start(self, poll_seconds: float, ready: Any = None) -> None:
            started.append((self.jobs, ready))

    monkeypatch.setenv("IG_DATABASE_URL", "postgresql://unused")
    monkeypatch.setenv("IG_ENTITY_MODEL", "multilingual")
    monkeypatch.setenv("IG_ENTITY_EXTRACTOR_URL", "http://extractor.test/gliner")
    monkeypatch.setattr(entity.extract, "Remote", served_by([]))
    monkeypatch.setattr(entity, "Worker", Worker)
    monkeypatch.setattr(entity, "register", lambda conn, package: None)
    monkeypatch.setattr(entity, "serving", lambda *workers: contextlib.nullcontext())
    monkeypatch.setattr(entity.uvicorn, "run", lambda app, **options: None)
    monkeypatch.setattr(entity.logs, "configure", lambda service: None)
    entity.main()
    [(extracts, ready), (resolves, none)] = started
    assert extracts == [entity.extract.JOB] and isinstance(ready.__self__, entity.extract.Remote)  # its `ready`
    assert resolves == [entity.resolve.JOB] and none is None  # the resolver needs no server


def test_the_process_refuses_a_batch_size_below_one() -> None:
    with pytest.raises(settings.SettingsError, match="IG_ENTITY_BATCH_SIZE is invalid"):
        settings.load(entity.Settings, {"IG_DATABASE_URL": "postgresql://unused", "IG_ENTITY_BATCH_SIZE": "0"})


@needs_database
def test_the_process_registers_its_profile_set_runs_both_workers_and_is_ready_on_its_schema(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[Any] = []

    def serve(app: Any, **options: Any) -> None:  # while it serves, a sealed batch is extracted and resolved
        served.append((rows(url, REGISTERED), app, options))
        bound(url)
        document(url, "a", ["Ada Ito met Bo Lund."])
        sealed(url)
        assert until(lambda: jobs(url) == [("entity.extract", "succeeded"), ("entity.resolve", "succeeded")])

    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "entity"))
    monkeypatch.setenv("IG_ENTITY_POLL_SECONDS", "0.1")
    monkeypatch.setattr(entity.uvicorn, "run", serve)
    monkeypatch.setattr(entity.logs, "configure", lambda service: None)
    released: list[bool] = []
    release = entity.Worker.release
    monkeypatch.setattr(entity.Worker, "release", lambda self: released.append(release(self)) or released[-1])
    entity.main()
    assert len(released) == 2  # both workers' jobs go back once the server returns
    [(registered, app, options)] = served
    assert registered == [
        ("resolution", "exact"),
        ("extractor", "multilingual"),
        ("extractor", "parity"),
        ("extractor", "stub"),
    ]
    assert options == {"host": "127.0.0.1", "port": 8083, "log_config": None}
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200  # the database is at the schema this release reads


def jobs(url: str) -> list[tuple[str, str]]:
    """A scheduler pass over corpus `c`; its jobs and their states."""
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")
    return rows(url, "SELECT job_type, status FROM pipeline.jobs ORDER BY 1")
