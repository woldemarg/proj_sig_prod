"""The model server's bundle (deploy/model-server, PL-210), as far as it is read from its files: the gateway is its only
way in, its models are the manifest's, and its script writes keys the gateway reads."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "deploy" / "model-server"


def test_only_the_gateway_is_published_and_on_loopback() -> None:
    compose = yaml.safe_load((BUNDLE / "compose.yaml").read_text(encoding="utf-8"))
    ports = {name: service["ports"] for name, service in compose["services"].items() if "ports" in service}
    assert ports == {"gateway": ["127.0.0.1:8080:8080"]}
    for model in ("embed", "gliner"):  # each on its own network, with the gateway only and no route out
        assert compose["services"][model]["networks"] == [model]
        assert compose["networks"][model] == {"internal": True}


def test_every_model_route_asks_for_a_key() -> None:
    template = (BUNDLE / "nginx" / "default.conf.template").read_text(encoding="utf-8")
    blocks = [block for block in re.findall(r"location [^{]*\{.*?\n    \}", template, re.S) if "proxy_pass" in block]
    assert len(blocks) == 3
    assert all('if ($key_user = "") { return 401; }' in block for block in blocks)


def test_the_images_hold_the_manifests_revisions() -> None:
    dockerfile = (BUNDLE / "Dockerfile").read_text(encoding="utf-8")
    manifest = json.loads((ROOT / "deploy" / "compose" / "models.json").read_text(encoding="utf-8"))
    revisions = {model["repository"]: model["revision"] for model in manifest["models"]}
    served = ("Qwen/Qwen3-Embedding-0.6B", "urchade/gliner_multi-v2.1", "microsoft/mdeberta-v3-base")
    assert all(repository in dockerfile for repository in served)
    assert set(re.findall(r"\b[0-9a-f]{40}\b", dockerfile)) == {revisions[repository] for repository in served}


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("openssl")), reason="needs bash and openssl")
def test_the_script_writes_one_key_per_user(tmp_path: Path) -> None:
    (tmp_path / "nginx").mkdir()
    script = shutil.copy(BUNDLE / "make-keys.sh", tmp_path)

    def run(*users: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", script, *users], capture_output=True, text=True, check=False)

    for refused in ((), ("a b",), ('x";',), ("ann", "ann")):
        assert run(*refused).returncode == 2
    assert not (tmp_path / ".env").exists()

    shown = dict(line.split() for line in run("ann", "bob").stdout.splitlines())
    assert list(shown) == ["ann", "bob"] and len(set(shown.values())) == 2
    keys = tmp_path / "nginx" / "keys.map"
    assert keys.read_text() == "".join(f'"Bearer {key}" {user};\n' for user, key in shown.items())
    assert re.fullmatch(r"BACKEND_KEY=[0-9a-f]{64}\n", (tmp_path / ".env").read_text())
    assert [path.stat().st_mode & 0o077 for path in (keys, tmp_path / ".env")] == [0, 0]
