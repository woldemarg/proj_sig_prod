"""A run's record (tools/compose/run.py): the one shape that every suite leaves (evals/README.md)."""

import json
import re
import subprocess
from pathlib import Path

import pytest
import run

README = (Path(__file__).resolve().parents[1] / "evals" / "README.md").read_text(encoding="utf-8")


def test_a_record_has_the_fields_that_the_readme_names() -> None:
    table = README.partition("## A run's record")[2]
    named = [name for cell in re.findall(r"^\| (`.*?`) \|", table, re.M) for name in re.findall(r"`(\w+)`", cell)]
    assert tuple(named) == run.FIELDS


def test_a_record_is_begun_once_and_filled_as_the_run_goes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    run.leave(tmp_path, suite="s")
    begun = json.loads((tmp_path / "run.json").read_text("utf-8"))
    assert tuple(begun) == run.FIELDS and begun["suite"] == "s"
    assert re.fullmatch(r"[0-9a-f]{40}(-dirty)?", begun["commit"]) and begun["started"].endswith("+00:00")
    assert {name for name, value in begun.items() if value is None} == {*run.FIELDS} - {"suite", "commit", "started"}
    monkeypatch.setenv("IG_CHAT_PROVIDER", "anthropic")  # another shell reads the run: the record stays the run's
    run.leave(tmp_path, usd=1.5)
    assert json.loads((tmp_path / "run.json").read_text("utf-8")) == begun | {"usd": 1.5}
    with pytest.raises(TypeError, match="colour"):
        run.leave(tmp_path, colour="red")


def test_a_folder_keeps_the_run_that_began_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    of = {"suite": "s", "dataset": {"name": "d"}, "model": "m", "profiles": {"agent": "a@1"}}
    for _ in range(2):  # and goes on with it
        run.leave(tmp_path, **of)
    before = (tmp_path / "run.json").read_bytes()
    for name, other in {"suite": "t", "dataset": {"name": "e"}, "model": "n", "profiles": {"agent": "b@1"}}.items():
        with pytest.raises(SystemExit, match=f"another {name}"):
            run.leave(tmp_path, **of | {name: other})
    assert (tmp_path / "run.json").read_bytes() == before


def test_a_run_whose_provider_nobody_names_is_not_begun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("IG_CHAT_PROVIDER", raising=False)
    with pytest.raises(SystemExit, match="IG_CHAT_PROVIDER is not set"):  # null would say that the stack has none
        run.leave(tmp_path, suite="s")
    assert not (tmp_path / "run.json").exists()


@pytest.mark.parametrize(("provider", "hosts"), [("openrouter", ["one", "two"]), ("anthropic", None)])
def test_the_hosts_are_those_that_the_named_provider_was_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider: str, hosts: list[str] | None
) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", provider)
    monkeypatch.setenv("IG_OPENROUTER_HOSTS", " one, ,two")
    run.leave(tmp_path, suite="s")
    record = json.loads((tmp_path / "run.json").read_text("utf-8"))
    assert (record["provider"], record["hosts"]) == (provider, hosts)


def test_a_checkout_whose_files_changed_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def git(*command: str) -> str:
        who = ["-c", "user.name=n", "-c", "user.email=e@x"]
        done = subprocess.run(["git", "-C", str(tmp_path), *who, *command], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    monkeypatch.setattr(run, "__file__", str(tmp_path / "run.py"))
    git("init", "-q")
    (tmp_path / "run.py").write_text("one", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "m")
    git("tag", "-a", "v1", "-m", "v1")
    head = git("rev-parse", "HEAD")
    assert run.commit() == head
    (tmp_path / "run.py").write_text("two", encoding="utf-8")
    assert run.commit() == f"{head}-dirty"


def test_a_run_outside_a_checkout_has_no_commit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run, "__file__", str(tmp_path / "run.py"))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert run.commit() is None
    monkeypatch.setenv("PATH", "")  # nor on a host without Git
    assert run.commit() is None
