"""A run's record (evals/README.md): `run.json` in the run's folder, of one shape for every suite, so that two runs are
compared by these files alone."""

import datetime as dt
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import httpx

FIELDS = (
    "suite",
    "dataset",
    "commit",
    "provider",
    "model",
    "hosts",
    "profiles",
    "started",
    "seconds",
    "usd",
    "metrics",
)
ONE = ("suite", "dataset", "model", "profiles")  # what a run is of: another has a folder of its own


def leave(folder: Path, **known: Any) -> None:
    """Writes what is known by now of the run in `folder` into its record; a field that is not known yet is null. The
    first call begins the record, with the checkout's commit and the chat provider and hosts that this process's
    environment names: the variables that the stack was started with. A folder keeps the run that began it: one of
    another set, model or corpus's bindings is refused."""
    if unknown := known.keys() - {*FIELDS}:
        raise TypeError(f"no field of a run's record: {', '.join(sorted(unknown))}")
    at = folder / "run.json"
    record = json.loads(at.read_text("utf-8")) if at.exists() else begun()
    if other := [name for name in ONE if name in known and record[name] not in (None, known[name])]:
        raise SystemExit(f"{folder} holds a run with another {' and '.join(other)}: give this one a folder of its own")
    at.write_text(json.dumps(record | known, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


def begun() -> dict[str, Any]:
    if (provider := os.environ.get("IG_CHAT_PROVIDER")) is None:
        raise SystemExit("IG_CHAT_PROVIDER is not set: name the stack's chat provider, or leave it empty for none")
    named = os.environ.get(f"IG_{provider.upper()}_HOSTS", "") if provider else ""
    return dict.fromkeys(FIELDS) | {
        "commit": commit(),
        "provider": provider or None,
        "hosts": [host for part in named.split(",") if (host := part.strip())] or None,
        "started": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
    }


def commit() -> str | None:
    """The checkout's commit, `-dirty` when its files differ from it; none outside one, or on a host without Git."""
    described = ["describe", "--always", "--dirty", "--abbrev=40", "--exclude", "*"]  # the commit, and no tag's name
    command = ["git", "-C", str(Path(__file__).parent), *described]
    try:
        return subprocess.run(command, capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


def bindings(api: httpx.Client, corpus: str) -> dict[str, str]:
    """The corpus's profiles, by kind."""
    return dict(api.get(f"/v1/corpora/{corpus}").raise_for_status().json()["profiles"])
