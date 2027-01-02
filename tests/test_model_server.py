"""The model server's bundle (deploy/model-server, PL-210), without its models: the gateway is its only way in, its
models are the manifest's, its script writes the keys, and the gateway, run before stand-ins of the models, asks for
them."""

import json
import os
import re
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import yaml
from ig_entity import mentions

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "deploy" / "model-server"
ROUTES = ("/embed/v1/embeddings", "/gliner", "/gliner/v1/ready")
STANDIN = 'server { listen 8000; location / { return 200 "$request_uri $http_authorization"; } }'
MODEL = """
    image: nginx:1.30.9-alpine
    build: !reset null
    command: !reset null
    gpus: !reset null
    healthcheck: !reset null
    volumes: ["./standin.conf:/etc/nginx/conf.d/default.conf:ro"]
"""
OVERRIDE = f"""
services:
  embed: {MODEL}
  gliner: {MODEL}
  gateway:
    ports: !override ["127.0.0.1:0:8080"]
"""


def docker_runs() -> bool:
    asked = (["docker", "info"], ["docker", "compose", "version"])
    return bool(shutil.which("docker")) and all(
        subprocess.run(command, capture_output=True, check=False).returncode == 0 for command in asked
    )


def make_keys(folder: Path, *users: str) -> dict[str, str]:
    """The script run in `folder`, and the key it shows for each user."""
    command = ["bash", str(folder / "make-keys.sh"), *users]
    shown = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    return dict(line.split() for line in shown.splitlines())


def test_only_the_gateway_is_published_and_on_loopback() -> None:
    compose = yaml.safe_load((BUNDLE / "compose.yaml").read_text(encoding="utf-8"))
    ports = {name: service["ports"] for name, service in compose["services"].items() if "ports" in service}
    assert ports == {"gateway": ["127.0.0.1:8080:8080"]}
    for model in ("embed", "gliner"):  # each on its own network, with the gateway only and no route out
        assert compose["services"][model]["networks"] == [model]
        assert compose["networks"][model] == {"internal": True}


def test_the_images_hold_the_manifests_revisions() -> None:
    dockerfile = (BUNDLE / "Dockerfile").read_text(encoding="utf-8")
    manifest = json.loads((ROOT / "deploy" / "compose" / "models.json").read_text(encoding="utf-8"))
    revisions = {model["repository"]: model["revision"] for model in manifest["models"]}
    served = ("Qwen/Qwen3-Embedding-0.6B", "urchade/gliner_multi-v2.1", "microsoft/mdeberta-v3-base")
    assert all(repository in dockerfile for repository in served)
    assert set(re.findall(r"\b[0-9a-f]{40}\b", dockerfile)) == {revisions[repository] for repository in served}


def test_the_servers_run_as_the_stack_s_profile_and_route_ask() -> None:
    """What the vectors and the scores depend on, which no answer of the servers shows."""
    services = yaml.safe_load((BUNDLE / "compose.yaml").read_text(encoding="utf-8"))["services"]
    embed, gliner = services["embed"]["command"], services["gliner"]["command"]
    assert "--dtype=float32" in embed and "--dtype=float32" in gliner

    gateway = json.loads((ROOT / "deploy" / "compose" / "gateway.qwen3.json").read_text(encoding="utf-8"))
    names = embed[embed.index("--served-model-name") + 1 :]
    assert gateway["routes"]["embedding_qwen3"]["model"] in names and "--runner=pooling" in embed

    [profile] = [p["config"] for p in mentions.PROFILES if (p["kind"], p["name"]) == ("extractor", "multilingual")]
    assert f"--model-id={profile['models']['default']['name']}" in gliner
    assert f"--max-model-len={profile['max_tokens']}" in gliner


@pytest.mark.skipif(
    os.name != "posix" or not (shutil.which("bash") and shutil.which("openssl")), reason="needs POSIX, bash and openssl"
)
def test_the_script_writes_one_key_per_user(tmp_path: Path) -> None:
    (tmp_path / "nginx").mkdir()
    script = shutil.copy(BUNDLE / "make-keys.sh", tmp_path)

    def run(*users: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", script, *users], capture_output=True, text=True, check=False)

    for refused in ((), ("a b",), ('x";',), ("ann", "ann")):
        assert run(*refused).returncode == 2
    assert not (tmp_path / ".env").exists()

    shown = make_keys(tmp_path, "ann", "bob")
    assert list(shown) == ["ann", "bob"] and len(set(shown.values())) == 2
    keys = tmp_path / "nginx" / "keys.map"
    assert keys.read_text() == "".join(f'"Bearer {key}" {user};\n' for user, key in shown.items())
    assert re.fullmatch(r"BACKEND_KEY=[0-9a-f]{64}\n", (tmp_path / ".env").read_text())
    assert [path.stat().st_mode & 0o077 for path in (keys, tmp_path / ".env")] == [0, 0]

    backend = (tmp_path / ".env").read_text()
    again = make_keys(tmp_path, "ann", "bob")
    assert not set(again.values()) & set(shown.values()) and again["ann"] in keys.read_text()
    assert (tmp_path / ".env").read_text() == backend  # the models keep their key, and so are not restarted


@pytest.fixture
def bundle(tmp_path: Path) -> Iterator[tuple[Path, list[str]]]:
    """A copy of the bundle with its keys not yet written and stand-ins for its models, and its Compose command."""
    folder = tmp_path / "bundle"
    shutil.copytree(BUNDLE, folder, ignore=shutil.ignore_patterns(".env*", "keys.map*"))
    (folder / "standin.conf").write_text(STANDIN)
    (folder / "standin.yaml").write_text(OVERRIDE)
    files = ["-f", str(folder / "compose.yaml"), "-f", str(folder / "standin.yaml")]
    compose = ["docker", "compose", "-p", f"model-server-{uuid.uuid4().hex[:8]}", *files]
    try:
        yield folder, compose
    finally:
        subprocess.run([*compose, "down", "-v", "-t", "1"], capture_output=True, check=False)


@pytest.mark.skipif(os.name != "posix" or not docker_runs(), reason="needs POSIX and Docker with Compose")
def test_the_gateway_asks_for_a_key_and_forwards_none_of_a_user_s(bundle: tuple[Path, list[str]]) -> None:
    folder, compose = bundle

    def run(*command: str) -> str:
        done = subprocess.run([*compose, *command], capture_output=True, text=True, check=False)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    old = make_keys(folder, "ann")["ann"]
    backend = (folder / ".env").read_text().strip().removeprefix("BACKEND_KEY=")
    run("up", "-d", "--wait")
    with httpx.Client(base_url=f"http://{run('port', 'gateway', '8080')}", timeout=30) as api:

        def get(path: str, key: str | None = None) -> httpx.Response:
            return api.get(path, headers={"Authorization": f"Bearer {key}"} if key else {})

        assert get("/health").status_code == 200
        assert [get(route, key).status_code for route in ROUTES for key in (None, "wrong")] == [401] * 6
        unlisted = ("/", "/embed/v1/models", "/gliner/", "/gliner/v1/models")
        assert [get(path, old).status_code for path in unlisted] == [404] * 4
        seen = [get(route, old).text for route in ROUTES]
        assert seen == [f"/v1/embeddings Bearer {backend}", "/gliner ", "/gliner/v1/ready "]

        with ThreadPoolExecutor(100) as pool:  # 20 a second and 40 waiting
            burst = list(pool.map(lambda _: get(ROUTES[0], old).status_code, range(100)))
        assert set(burst) == {200, 429}

        new = make_keys(folder, "ann")["ann"]
        run("exec", "-T", "gateway", "nginx", "-t")
        run("exec", "-T", "gateway", "nginx", "-s", "reload")
        until = time.monotonic() + 20  # the old workers leave after the reload's answer
        while get("/gliner", old).status_code != 401 and time.monotonic() < until:
            time.sleep(0.1)
        assert [get("/gliner", key).status_code for key in (old, new)] == [401, 200]
