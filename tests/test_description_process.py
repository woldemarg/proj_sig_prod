"""The description process (06 §9): `python -m ig_description` registers the service's profile set and serves
`/health`, `/ready` and `/metrics`, and runs its worker of the two passport jobs (`HANDLERS`, which the job tests use
as well)."""

from typing import Any

import ig_description.__main__ as description
import pytest
from fastapi.testclient import TestClient
from ig_common import settings
from pgtest import needs_database, role_url, rows

UNREACHABLE = "postgresql://description:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port
# what the process needs beside its database: navigation's token, the gateway and its own token there
NEEDED = {"IG_DESCRIPTION_NAVIGATION_TOKEN": "n", "IG_LLM_GATEWAY_URL": "http://gateway", "IG_SERVICE_TOKEN": "s"}


def test_the_process_serves_on_loopback_by_default_and_needs_its_database() -> None:
    config = settings.load(description.Settings, NEEDED | {"IG_DATABASE_URL": "postgresql://unused"})
    assert (config.description_http_host, config.description_http_port) == ("127.0.0.1", 8086)
    with pytest.raises(settings.SettingsError, match="IG_DATABASE_URL is missing"):
        settings.load(description.Settings, NEEDED)


def test_the_app_is_not_ready_while_its_database_is_out_of_reach() -> None:
    with TestClient(description.create(UNREACHABLE)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503


def test_the_process_ends_when_it_cannot_register_its_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in (NEEDED | {"IG_DATABASE_URL": UNREACHABLE}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(description.logs, "configure", lambda service: None)
    monkeypatch.setattr(description.uvicorn, "run", lambda app, **options: pytest.fail("served"))
    with pytest.raises(SystemExit) as ended:
        description.main()
    assert ended.value.code == 1  # its restart policy starts it again, as the other processes


def test_the_process_traces_to_its_own_project_for_the_days_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[tuple[Any, ...]] = []
    traced = {"IG_MLFLOW_URL": "http://mlflow:5000", "IG_TRACE_DAYS": "3"}
    for name, value in (NEEDED | traced | {"IG_DATABASE_URL": UNREACHABLE}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(description.logs, "configure", lambda service: None)
    monkeypatch.setattr(description.tracing, "start", lambda *given: started.append(given))
    with pytest.raises(SystemExit):  # by its database, and not before it traces
        description.main()
    assert started == [("http://mlflow:5000", "node-descriptions", 3)]


@needs_database
def test_the_process_registers_its_profiles_the_same_twice_and_is_ready_on_a_migrated_database(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[dict[str, Any]] = []
    for name, value in (NEEDED | {"IG_DATABASE_URL": role_url(db_url, "description")}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(description.logs, "configure", lambda service: None)
    monkeypatch.setattr(description.uvicorn, "run", lambda app, **options: served.append(options))
    description.main()
    description.main()
    assert served == [{"host": "127.0.0.1", "port": 8086, "log_config": None}] * 2
    registered = "SELECT kind, name FROM pipeline_api.profiles_v1 WHERE kind IN ('passport', 'summary') ORDER BY 1, 2"
    assert rows(db_url, registered) == [("passport", "default"), ("summary", "default")]
    with TestClient(description.create(role_url(db_url, "description"))) as client:
        assert client.get("/ready").status_code == 200
