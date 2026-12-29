"""Traces in MLflow (11 §7), as far as the packages, the settings and the Compose files carry them; `ig_common.tracing`
itself is held in `libs/ig_common/tests/test_tracing.py`."""

import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml
from ig_agent import __main__ as agent
from ig_common import settings, tracing
from ig_description import __main__ as description
from tracetest import traced

ROOT = Path(__file__).resolve().parents[1]
NEEDED = {
    "IG_DATABASE_URL": "postgresql://one@host/db",
    "IG_LLM_GATEWAY_URL": "http://gateway",
    "IG_SERVICE_TOKEN": "t",
    "IG_NAVIGATION_API_URL": "http://navigation",
    "IG_DESCRIPTION_NAVIGATION_TOKEN": "t",
}


def test_the_two_services_that_trace_install_the_package_and_no_other_does() -> None:
    declared = {path.parent.name: tomllib.loads(path.read_text("utf-8")) for path in ROOT.glob("services/*/*.toml")}
    asked = {
        name: [one for one in project["project"]["dependencies"] if one.startswith("ig-common") and "tracing" in one]
        for name, project in declared.items()
    }
    assert {name for name, extras in asked.items() if extras} == {"agent", "description"}


@pytest.mark.parametrize("service", [agent, description])
def test_a_service_without_a_server_s_address_traces_nothing_and_needs_no_variable(service: type) -> None:
    for given in ({}, {"IG_MLFLOW_URL": " ", "IG_TRACE_DAYS": ""}):
        held = settings.load(service.Settings, NEEDED | given)
        assert (held.mlflow_url, held.trace_days) == (None, 14), given


@pytest.mark.parametrize("service", [agent, description])
def test_the_days_a_trace_is_kept_are_a_whole_number_from_none_to_ten_years(service: type) -> None:
    for days in ("0", "14", "3650"):
        assert settings.load(service.Settings, NEEDED | {"IG_TRACE_DAYS": days}).trace_days == int(days)
    for days in ("-1", "3651", "2.5", "two"):
        with pytest.raises(settings.SettingsError, match="IG_TRACE_DAYS is invalid"):
            settings.load(service.Settings, NEEDED | {"IG_TRACE_DAYS": days})


def test_tracing_is_on_only_once_its_own_server_has_answered() -> None:
    for _ in range(2):  # the second time with the first one's queue at hand
        with traced() as server:
            with tracing.root("turn", None):
                pass
            assert tracing.drained(5) and len(server.traces) == 1
            held: Any = tracing._queue
            assert (held._queue.maxsize, held._max_workers) == (200, 2)  # what may wait, and SQLite's writers


def test_the_override_starts_the_server_the_two_services_write_to_and_shows_it_on_the_loopback_alone() -> None:
    file = yaml.safe_load((ROOT / "deploy/compose/tracing.yaml").read_text("utf-8"))
    server, *others = (file["services"].pop(name) for name in ("mlflow", "agent", "description"))
    assert not file["services"]
    held = tracing.Settings.model_fields
    for service in others:
        days = f"${{IG_TRACE_DAYS:-{held['trace_days'].default}}}"  # one default, with Compose and without
        assert service == {"environment": {"IG_MLFLOW_URL": "http://mlflow:5000", "IG_TRACE_DAYS": days}}  # no wait
    assert server["ports"] == ["127.0.0.1:${IG_MLFLOW_PORT:-8090}:5000"]
    assert server["environment"]["MLFLOW_DISABLE_TELEMETRY"] == "true"
    hosts = server["environment"]["MLFLOW_SERVER_ALLOWED_HOSTS"].split(",")
    assert {"mlflow:5000", "127.0.0.1:${IG_MLFLOW_PORT:-8090}"} <= set(hosts) and "*" not in "".join(hosts)
    base = yaml.safe_load((ROOT / "deploy/compose/compose.yaml").read_text("utf-8"))["x-hardened"]
    assert server.items() >= base.items() and server["volumes"] == ["mlflow:/mlflow"]
    pinned = tomllib.loads((ROOT / "libs/ig_common/pyproject.toml").read_text("utf-8"))["project"]
    assert pinned["optional-dependencies"]["tracing"] == [f"mlflow-tracing=={server['image'].rpartition(':v')[2]}"]
    sample = (ROOT / "env.sample").read_text("utf-8").splitlines()
    assert {f"IG_TRACE_DAYS={held['trace_days'].default}", "IG_MLFLOW_PORT=8090"} <= set(sample)
