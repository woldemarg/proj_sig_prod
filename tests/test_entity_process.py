"""The entity process (03 §9; PL-28): `python -m ig_entity` registers the service's profile set and serves `/health`,
`/ready` and `/metrics`, configured by `IG_*` variables (11 §4)."""

import json
import os
import subprocess
import sys
from typing import Any

import ig_entity.__main__ as entity
import pytest
from fastapi.testclient import TestClient
from pgtest import needs_database, role_url, rows

UNREACHABLE = "postgresql://entity:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port: refused, or a timeout


def test_the_process_ends_with_a_log_line_when_it_cannot_reach_its_database() -> None:
    env = os.environ | {"IG_DATABASE_URL": UNREACHABLE, "IG_ENTITY_HTTP_PORT": "0"}
    result = subprocess.run([sys.executable, "-m", "ig_entity"], env=env, capture_output=True, timeout=60)
    assert result.returncode == 1  # its restart policy starts it again
    lines = [json.loads(line) for line in result.stdout.decode().splitlines()]
    assert all(line["service.name"] == "entity" for line in lines)
    assert any(line["message"] == "the profile set was not registered" for line in lines)


@needs_database
def test_the_process_registers_its_profile_set_and_is_ready_on_its_schema(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[Any] = []
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "entity"))
    monkeypatch.setattr(entity.uvicorn, "run", lambda app, **options: served.append((app, options)))
    monkeypatch.setattr(entity.logs, "configure", lambda service: None)
    entity.main()
    registered = "SELECT kind, name FROM pipeline_api.profiles_v1 WHERE kind IN ('extractor', 'resolution') ORDER BY 2"
    assert rows(url, registered) == [("resolution", "exact"), ("extractor", "parity"), ("extractor", "stub")]
    [(app, options)] = served
    assert options == {"host": "127.0.0.1", "port": 8083, "log_config": None}
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200  # the database is at the schema this release reads
