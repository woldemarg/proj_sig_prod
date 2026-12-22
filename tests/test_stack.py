"""scripts/stack.py: the Compose files `up` takes for a host, and the model files it fetches. Docker is replaced by a
recorder; the model hub by a folder."""

import ast
import hashlib
import json
from pathlib import Path

import pytest
import stack

URLS = {"IG_EMBEDDER_URL": "http://embedder/v1", "IG_EXTRACTOR_URL": "http://extractor/gliner"}
BOTH = {"embeddings", "entity"}


@pytest.mark.parametrize(
    ("args", "env", "gpu", "files", "fetched"),
    [
        ([], {}, True, ["compose.yaml", "models.yaml"], BOTH),
        ([], {}, False, ["compose.yaml", "models.yaml", "cpu.yaml"], BOTH),
        (["--cpu"], {}, None, ["compose.yaml", "models.yaml", "cpu.yaml"], BOTH),
        (["--stub"], {}, None, ["compose.yaml"], set()),
        ([], URLS, None, ["compose.yaml", "models.yaml"], set()),
        (["--cpu"], URLS, None, ["compose.yaml", "models.yaml"], set()),
        ([], URLS | {"IG_EMBEDDER_URL": ""}, True, ["compose.yaml", "models.yaml"], {"embeddings"}),
    ],
)
def test_up_takes_the_files_of_the_host_and_of_the_models_places(
    args: list[str],
    env: dict[str, str],
    gpu: bool | None,
    files: list[str],
    fetched: set[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[list[str]] = []
    asked: list[set[str]] = []

    def call(command: list[str]) -> int:
        calls.append(command)
        return 0

    def probe() -> bool:
        assert gpu is not None, "Docker was asked for a GPU no model needs"
        return gpu

    monkeypatch.setattr(stack.subprocess, "call", call)
    monkeypatch.setattr(stack, "variables", lambda _: env)
    monkeypatch.setattr(stack, "gpu", probe)
    monkeypatch.setattr(stack, "fetch", asked.append)
    monkeypatch.setattr(stack, "MODELS", tmp_path / "models")
    assert stack.up(tmp_path / ".env", args) == 0
    assert [Path(part).name for part in calls[-1] if part.endswith(".yaml")] == files
    assert asked == [fetched]
    assert (tmp_path / ".env").read_bytes() == (stack.ROOT / "env.sample").read_bytes()


def test_fetch_downloads_only_what_is_missing_and_keeps_no_other_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    held, missing = b"held", b"missing"
    files = {"held.json": held, "sub/missing.json": missing}
    listed = {name: [len(body), hashlib.sha256(body).hexdigest()] for name, body in files.items()}
    model = {"repository": "org/name", "revision": "r1", "files": listed}
    manifest = {"models": [model | {"process": "embeddings"}, model | {"process": "entity", "repository": "org/other"}]}
    (tmp_path / "models.json").write_text(json.dumps(manifest))
    source = tmp_path / "hub/org/name/resolve/r1/sub/missing.json"  # the held file is not on the hub
    source.parent.mkdir(parents=True)
    source.write_bytes(b"another")
    models = tmp_path / "models"
    (models / "name").mkdir(parents=True)
    (models / "name/held.json").write_bytes(held)
    monkeypatch.setattr(stack, "COMPOSE", tmp_path)
    monkeypatch.setattr(stack, "MODELS", models)
    monkeypatch.setattr(stack, "HUB", (tmp_path / "hub").as_uri())

    with pytest.raises(SystemExit, match="not the file the manifest names"):
        stack.fetch({"embeddings"})
    assert [path.name for path in models.rglob("*") if path.is_file()] == ["held.json"]

    source.write_bytes(missing)
    stack.fetch({"embeddings"})
    assert (models / "name/sub/missing.json").read_bytes() == missing
    assert not (models / "other").exists()


def test_the_script_parses_on_the_oldest_python_it_names() -> None:
    ast.parse(Path(stack.__file__).read_text(encoding="utf-8"), feature_version=(3, 9))
