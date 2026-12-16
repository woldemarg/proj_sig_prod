"""The request budget of `tools/compose/demo.py` (PL-93): its ledger and its check, without a Compose project."""

from pathlib import Path

import demo
import pytest


@pytest.mark.parametrize(
    ("routes", "key"),
    [
        ("gateway.json", "IG_EMBEDDING_STUB_KEY"),
        ("gateway.gemini.json", "None"),
        ("gateway.gemini-chat.json", "IG_ANTHROPIC_API_KEY"),
        ("gateway.qwen3.json", "None"),
        ("gateway.qwen3-chat.json", "IG_ANTHROPIC_API_KEY"),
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
