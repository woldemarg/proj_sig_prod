"""The analytics process (05 §9): `python -m ig_analytics` registers the service's profile set, serves `/health`,
`/ready` and `/metrics` and runs the run's worker (`tests/test_analytics_run.py` runs a job through it)."""

from typing import Any

import ig_analytics.__main__ as analytics
import pytest
from fastapi.testclient import TestClient
from ig_common import settings
from pgtest import needs_database, role_url, rows

UNREACHABLE = "postgresql://analytics:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port


def test_the_process_serves_on_loopback_by_default_and_needs_its_database() -> None:
    config = settings.load(analytics.Settings, {"IG_DATABASE_URL": "postgresql://unused"})
    assert (config.analytics_http_host, config.analytics_http_port) == ("127.0.0.1", 8085)
    assert (config.analytics_export_timeout, config.analytics_keep_runs) == (300, 3)
    with pytest.raises(settings.SettingsError, match="IG_DATABASE_URL is missing"):
        settings.load(analytics.Settings, {})
    for name, value in (("IG_ANALYTICS_KEEP_RUNS", "-1"), ("IG_ANALYTICS_EXPORT_TIMEOUT", "0")):
        with pytest.raises(settings.SettingsError, match=f"{name} is invalid"):
            settings.load(analytics.Settings, {"IG_DATABASE_URL": "postgresql://unused", name: value})


def test_the_app_is_not_ready_while_its_database_is_out_of_reach() -> None:
    with TestClient(analytics.create(UNREACHABLE)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503


def test_the_process_ends_when_it_cannot_register_its_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_DATABASE_URL", UNREACHABLE)
    monkeypatch.setattr(analytics.logs, "configure", lambda service: None)
    monkeypatch.setattr(analytics.uvicorn, "run", lambda app, **options: pytest.fail("served"))
    with pytest.raises(SystemExit) as ended:
        analytics.main()
    assert ended.value.code == 1  # its restart policy starts it again, as the other processes


@needs_database
def test_the_process_registers_its_profiles_the_same_twice_and_is_ready_on_a_migrated_database(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[dict[str, Any]] = []
    monkeypatch.setenv("IG_DATABASE_URL", role_url(db_url, "analytics"))
    monkeypatch.setattr(analytics.logs, "configure", lambda service: None)
    monkeypatch.setattr(analytics.uvicorn, "run", lambda app, **options: served.append(options))
    analytics.main()
    analytics.main()
    assert served == [{"host": "127.0.0.1", "port": 8085, "log_config": None}] * 2
    registered = "SELECT kind, name FROM pipeline_api.profiles_v1 WHERE kind = 'analytics' ORDER BY name"
    assert rows(db_url, registered) == [("analytics", "demo"), ("analytics", "multilingual")]  # both sets
    with TestClient(analytics.create(role_url(db_url, "analytics"))) as client:
        assert client.get("/ready").status_code == 200
