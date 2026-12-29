"""The coordinator process (09 §10; plan decision 11): `python -m ig_coordinator` serves the operations API on its main
thread and runs the scheduler loop on another, configured by `IG_*` variables (11 §4) and logging JSON lines (11 §7).
"""

import json
import os
import socket
import subprocess
import sys

import httpx
import pytest
from ig_common import settings
from ig_coordinator.__main__ import Settings
from ingestiontest import OPERATOR
from pgtest import needs_database, role_url
from pipelinetest import PROFILE, bind, seal, until

PROCESSED = "chunking=p,embedding=p,extractor=p,resolution=p,structural=p,growth=p,analytics=p,passport=p,layout=p"
REQUIRED = {"IG_DATABASE_URL": "postgresql://unused", "IG_COORDINATOR_DEFAULT_PROFILES": PROCESSED}


def test_the_process_refuses_to_start_without_its_database() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("IG_")}
    result = subprocess.run([sys.executable, "-m", "ig_coordinator"], env=env, capture_output=True, timeout=60)
    assert result.returncode == 1
    assert "IG_DATABASE_URL is missing" in result.stderr.decode()


def test_the_process_listens_on_loopback_unless_its_container_says_otherwise() -> None:
    config = settings.load(Settings, REQUIRED)
    assert config.coordinator_http_host == "127.0.0.1"  # plan decision 12: no open port before the proxy


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("IG_COORDINATOR_POLL_SECONDS", "0"),  # it would spin the loop
        ("IG_COORDINATOR_POLL_SECONDS", "inf"),  # a wait too long for `Event.wait`
        ("IG_COORDINATOR_HTTP_PORT", "65536"),
        ("IG_COORDINATOR_DEFAULT_PROFILES", PROCESSED.replace(",layout=p", "")),  # a kind a corpus is processed under
        ("IG_COORDINATOR_DEFAULT_PROFILES", PROCESSED + ",growth=q"),  # a kind twice
        ("IG_COORDINATOR_DEFAULT_PROFILES", PROCESSED + ",other=p"),  # no such kind
        ("IG_COORDINATOR_DEFAULT_PROFILES", PROCESSED + ",summary"),  # a kind without its name
    ],
)
def test_the_process_refuses_a_value_outside_its_bounds(name: str, value: str) -> None:
    with pytest.raises(settings.SettingsError, match=f"{name} is invalid"):
        settings.load(Settings, REQUIRED | {name: value})


def test_the_default_profiles_name_every_kind_a_corpus_is_processed_under_and_three_may_be_left_out() -> None:
    assert settings.load(Settings, REQUIRED).coordinator_default_profiles == {
        pair.split("=")[0]: "p" for pair in PROCESSED.split(",")
    }
    with_both = REQUIRED | {"IG_COORDINATOR_DEFAULT_PROFILES": PROCESSED + ",summary=q,agent=r"}
    named = settings.load(Settings, with_both).coordinator_default_profiles
    assert (named["summary"], named["agent"]) == ("q", "r")


def ready(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/ready", timeout=2).status_code == 200
    except httpx.TransportError:
        return False


@needs_database
def test_the_process_serves_the_api_and_schedules_the_event_log(url: str) -> None:
    bind(url, growth=PROFILE)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = (
        os.environ
        | REQUIRED
        | {
            "IG_DATABASE_URL": role_url(url, "coordinator"),
            "IG_COORDINATOR_HTTP_PORT": str(port),
            "IG_COORDINATOR_POLL_SECONDS": "0.05",
        }
    )
    command = [sys.executable, "-m", "ig_coordinator"]
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            assert until(lambda: ready(port), 30)
            seal(url, "c", 1)

            def listed() -> list[str]:
                response = httpx.get(f"http://127.0.0.1:{port}/v1/jobs", headers=OPERATOR, timeout=5)
                return [job["job_type"] for job in response.json()["items"]]

            assert until(lambda: listed() == ["graph.grow_latent"])
        finally:
            process.kill()
        output = process.communicate(timeout=10)[0].decode().splitlines()
    assert output and all(json.loads(line)["service.name"] == "coordinator" for line in output)
