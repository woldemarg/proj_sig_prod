"""The Compose project in one command, the same on Linux, macOS and Windows (11 §2.1):

    uv run scripts/stack.py up              # the real models, on the GPU when Docker reaches one, else the processor
    uv run scripts/stack.py up --stub       # the stub stack: no model
    uv run scripts/stack.py down            # stops it; `down -v` erases its data too
    uv run scripts/stack.py logs -f entity  # `ps`, `restart` and `exec` likewise

`python3 scripts/stack.py` does the same without uv: the standard library alone, Python 3.9 or newer.
"""

# /// script
# requires-python = ">=3.9"
# ///

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "deploy" / "compose"
MODELS = ROOT / "models"
HUB = "https://huggingface.co"
PROVIDERS = ("anthropic", "openrouter")  # of the chat model, each with a routes file of its name


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False
    )
    parser.add_argument("--env-file", type=Path, help="the variables' file; `.env` at the root unless given")
    parser.add_argument("command", help="`up`, or a docker compose command that needs no file: down, ps, logs, exec")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="its arguments")
    options = parser.parse_args(argv)
    if not shutil.which("docker"):
        sys.exit("docker is not installed: https://docs.docker.com/get-started/get-docker/")
    if options.env_file and not options.env_file.is_file():
        sys.exit(f"no such file: {options.env_file}")
    env_file = (options.env_file or ROOT / ".env").resolve()
    if options.command == "up":
        return up(env_file, options.args)
    # by the project's name alone, Compose finds every container and volume; COMPOSE_FILE, from the shell or a `.env`
    # of the current folder, would narrow it to one file's
    name = variables(env_file)["COMPOSE_PROJECT_NAME"]
    command = ["docker", "compose", "-p", name, options.command, *options.args]
    env = {name: value for name, value in os.environ.items() if name != "COMPOSE_FILE"}
    return subprocess.call(command, env=env | {"COMPOSE_DISABLE_ENV_FILE": "1"})


def up(env_file: Path, args: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="stack.py up", allow_abbrev=False)
    models = parser.add_mutually_exclusive_group()
    models.add_argument("--cpu", action="store_true", help="the models on the processor, whatever the host has")
    models.add_argument("--stub", action="store_true", help="the stub stack, without models")
    options = parser.parse_args(args)
    if subprocess.call(["docker", "info", "--format", "Docker {{.ServerVersion}}, {{.OSType}}/{{.Architecture}}"]):
        sys.exit("Docker does not answer: start it, or on Linux give your user access to it (the `docker` group)")
    if not env_file.exists():
        shutil.copyfile(ROOT / "env.sample", env_file)
        print(f"created {env_file} from env.sample")
    env = variables(env_file)
    model = "" if options.stub else chat(env)
    print(model, end="", flush=True)
    tracing = not options.stub and traced(env)
    local = set() if options.stub else in_stack(env)
    processor = bool(local) and (options.cpu or not gpu())
    if local:
        print("models in the stack run on the", "processor" if processor else "GPU", flush=True)
    MODELS.mkdir(exist_ok=True)  # else Docker makes it, and on Linux root owns it
    fetch(local)
    names = ["compose.yaml"] + ["models.yaml"] * (not options.stub) + ["cpu.yaml"] * processor
    names += ["tracing.yaml"] * tracing
    files = [part for name in names for part in ("-f", str(COMPOSE / name))]
    command = ["docker", "compose", "--env-file", str(env_file), *files, "up", "--wait", "--build", "--remove-orphans"]
    if code := subprocess.call(command):
        print("the stack did not start; the reason is above or in `stack.py logs <service>`", file=sys.stderr)
        if tracing:
            print("if it is MLflow, IG_MLFLOW_PORT moves its page and IG_TRACE_DAYS=0 leaves it out", file=sys.stderr)
        return code
    page = f"http://127.0.0.1:{env.get('IG_PROXY_PORT') or 8080}/"
    print(f"{model}ready: {page} (sign in with IG_PROXY_TOKEN_ADMIN of {env_file})")
    if tracing:
        print(f"what the model is given and answers: http://127.0.0.1:{env.get('IG_MLFLOW_PORT') or 8090}/")
    return 0


def variables(env_file: Path) -> dict[str, str]:
    """The variables as Compose resolves them: the shell's over the file's, and the project's name."""
    given = ["--env-file", str(env_file)] if env_file.exists() else []
    command = ["docker", "compose", *given, "-f", str(COMPOSE / "compose.yaml"), "config", "--environment"]
    done = subprocess.run(command, stdout=subprocess.PIPE, encoding="utf-8")
    if done.returncode:
        sys.exit("Docker Compose 2.30 or newer is needed, and a variables' file it can read")
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)


def chat(env: dict[str, str]) -> str:
    """Lines that say which chat model the stack starts with, never a value that may be a key; a provider it does not
    know, or one without its key, stops the start. What only looks like a slip is a hint: both keys may be there on
    purpose, and the agent itself refuses a profile that its model's window does not hold."""
    provider, one = env.get("IG_CHAT_PROVIDER", ""), " or ".join(PROVIDERS)
    if provider and provider not in PROVIDERS:
        sys.exit(f"IG_CHAT_PROVIDER names no provider: leave it empty, for no chat model, or name {one}")
    if not provider:
        keyed = any(env.get(f"IG_{name.upper()}_API_KEY", "").strip() for name in PROVIDERS)
        hint = f"; IG_CHAT_PROVIDER is empty, so no key is used: name {one}" if keyed else ""
        return f"no chat model: no description is written and no agent answers, in any corpus{hint}\n"
    prefix = f"IG_{provider.upper()}"
    if not env.get(f"{prefix}_API_KEY", "").strip():
        sys.exit(f"IG_CHAT_PROVIDER is `{provider}`, and {prefix}_API_KEY is empty")
    model, agent = env.get(f"{prefix}_MODEL") or "its default model", env.get("IG_AGENT_MODEL")
    said = f"the chat model: {provider}, {model}" + (f"; {agent} for the agent" if agent else "") + "\n"
    if provider == "openrouter" and not env.get("IG_OPENROUTER_HOSTS", "").strip(" ,"):
        said += "IG_OPENROUTER_HOSTS is empty: the provider picks a host for each request\n"
    profile, window = env.get("IG_AGENT_PROFILE") or "window-200k", env.get("IG_AGENT_CONTEXT_TOKENS") or "200000"
    named = re.fullmatch(r"window-(\d+)k", profile)
    if named and window.isdigit() and int(named[1]) * 1000 > int(window):
        said += f"IG_AGENT_PROFILE is for a window of {named[1]},000 tokens and IG_AGENT_CONTEXT_TOKENS is {window}: "
        said += "the agent may refuse its turns\n"
    return said


def traced(env: dict[str, str]) -> bool:
    """Whether MLflow is started: with a chat model, unless its traces are kept for 0 days. Days that the services
    would refuse stop the start."""
    days = env.get("IG_TRACE_DAYS", "").strip() or "14"
    if not re.fullmatch("[0-9]+", days) or int(days) > 3650:
        sys.exit("IG_TRACE_DAYS is no whole number from 0 to 3650: the days a trace is kept, or 0 for no tracing")
    return bool(env.get("IG_CHAT_PROVIDER")) and int(days) > 0


def in_stack(env: dict[str, str]) -> set[str]:
    """The manifest's processes whose model runs in the stack: those without a server's address (PL-122)."""
    addresses = {"embeddings": "IG_EMBEDDER_URL", "entity": "IG_EXTRACTOR_URL"}
    return {process for process, variable in addresses.items() if not env.get(variable)}


def gpu() -> bool:
    """Whether a container sees an NVIDIA GPU. A host's GPU that Docker does not reach stops the start."""
    [image] = re.findall(r"^FROM (python:\S+)$", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.MULTILINE)
    probe = ["docker", "run", "--rm", "--gpus", "all", image, "nvidia-smi"]
    print("asking Docker for an NVIDIA GPU", flush=True)
    seen = subprocess.run(probe, capture_output=True, encoding="utf-8", errors="replace")
    if seen.returncode == 0:
        return True
    if shutil.which("nvidia-smi") and subprocess.run(["nvidia-smi"], capture_output=True).returncode == 0:
        sys.exit(
            f"{seen.stderr.strip()}\nthis host has an NVIDIA GPU that Docker does not reach: install the NVIDIA "
            "Container Toolkit (README 3.1), or run the models on the processor with `up --cpu`"
        )
    return False


def fetch(processes: set[str]) -> None:
    """Downloads the files of the processes' models that `models/` lacks, each checked against the manifest."""
    manifest: dict[str, Any] = json.loads((COMPOSE / "models.json").read_text(encoding="utf-8"))
    for model in manifest["models"]:
        if model["process"] not in processes:
            continue
        folder = MODELS / model["repository"].split("/")[1]
        for name, (size, sha) in model["files"].items():
            to = folder / name
            if to.is_file() and to.stat().st_size == size:
                continue  # `model-init` checks its SHA-256
            print(f"downloading {to.relative_to(MODELS)} ({size / 1e6:,.1f} MB)", flush=True)
            to.parent.mkdir(parents=True, exist_ok=True)
            part = to.with_name(to.name + ".part")
            digest = hashlib.sha256()
            url = f"{HUB}/{model['repository']}/resolve/{model['revision']}/{name}"
            with urllib.request.urlopen(url, timeout=60) as response, part.open("wb") as file:
                while block := response.read(1 << 20):
                    digest.update(block)
                    file.write(block)
            if digest.hexdigest() != sha:
                part.unlink()
                sys.exit(f"{name} of {model['repository']} is not the file the manifest names; run `up` again")
            part.replace(to)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except OSError as error:  # a download that failed, a folder that cannot be written
        sys.exit(f"{error}; run it again")
