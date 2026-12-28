"""The request budget of `tools/compose/demo.py` (PL-93): its ledger and its check, without a Compose project."""

import subprocess
import sys
import time
from pathlib import Path

import demo
import pytest


@pytest.mark.parametrize(
    ("routes", "key"),
    [
        ("gateway.json", "IG_EMBEDDING_STUB_KEY"),
        ("gateway.gemini.json", "None"),
        ("gateway.gemini-anthropic.json", "IG_ANTHROPIC_API_KEY"),
        ("gateway.gemini-openrouter.json", "IG_OPENROUTER_API_KEY"),
        ("gateway.qwen3.json", "None"),
        ("gateway.qwen3-anthropic.json", "IG_ANTHROPIC_API_KEY"),
        ("gateway.qwen3-openrouter.json", "IG_OPENROUTER_API_KEY"),
    ],
)
def test_model_mode_knows_the_providers_summary_route_from_the_stubs(
    routes: str, key: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = (demo.ROOT / "deploy" / "compose" / routes).as_posix()  # into a string literal: no backslash escapes
    exec(demo.PROVIDER.replace("/config/gateway.json", path))
    assert capsys.readouterr().out.strip() == key


def test_the_request_that_reaches_the_budget_is_made_and_a_burst_that_would_pass_it_is_not() -> None:
    assert not demo.over(3999, 1) and demo.over(4000, 1)  # one at a time
    assert not demo.over(3992, 8) and demo.over(3993, 8)  # eight at once, counted before they start


def test_an_empty_ledger_gets_its_header_and_counts_every_phase(tmp_path: Path) -> None:
    path = tmp_path / "ledger.tsv"
    path.touch()
    assert demo.ledger(str(path)) == 0
    for phase, made in (("one", 34), ("two", 13)):
        with path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(f"2026-12-10\t{phase}\t{made}\tp\n")
        assert demo.ledger(str(path)) == {"one": 34, "two": 47}[phase]


def test_a_ledger_whose_first_line_is_not_its_header_ends_the_run(tmp_path: Path) -> None:
    path = tmp_path / "ledger.tsv"
    path.write_text("2026-12-10\tone\t34\tp\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        demo.ledger(str(path))


def test_the_gateway_s_counters_are_read_from_the_command_s_output(monkeypatch: pytest.MonkeyPatch) -> None:
    line = 'ig_gateway_tokens_total{caller="ingestion",route="embedding_qwen3"} 42.0'
    monkeypatch.setattr(demo, "COMPOSE", [sys.executable, "-c", f"print({line!r}); print('not a counter')", "--"])
    assert demo.metrics() == [("ig_gateway_tokens_total", {"caller": "ingestion", "route": "embedding_qwen3"}, 42.0)]


def test_a_read_past_its_timeout_ends_though_a_child_of_its_command_still_holds_the_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # the command leaves a child of its own running, as `docker compose` leaves its plugin when an exec hangs
    left = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'])"
    monkeypatch.setattr(demo, "COMPOSE", [sys.executable, "-c", f"{left}; time.sleep(15)", "--"])
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        demo.metrics(timeout=1)
    assert time.monotonic() - began < 10  # not the child's 15 s


def test_a_failed_read_stops_with_what_the_command_said(monkeypatch: pytest.MonkeyPatch) -> None:
    said = "import sys; print('no such service', file=sys.stderr); sys.exit(3)"
    monkeypatch.setattr(demo, "COMPOSE", [sys.executable, "-c", said, "--"])
    with pytest.raises(subprocess.CalledProcessError) as failed:
        demo.metrics()
    assert failed.value.returncode == 3 and "no such service" in failed.value.stderr


def test_a_script_is_read_by_the_service_s_interpreter_and_its_json_line_returned(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    echo = "import json, sys; print(json.dumps([sys.stdin.read(), sys.argv[-2:]])); print('a warning', file=sys.stderr)"
    monkeypatch.setattr(demo, "COMPOSE", [sys.executable, "-c", echo, "--"])
    assert demo.inside("the script", "one", "two") == ["the script", ["one", "two"]]
