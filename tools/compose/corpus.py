"""A corpus on the Compose project (12 §2, M-demo; 02 §6.5), run on the host:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run python tools/compose/corpus.py <corpus_id> [--titles FILE | --directory DIR] [--extractor stub|parity]

It registers the default profile sets of ingestion, graph and entity through the operations API and creates
`<corpus_id>` bound to one profile of every kind: the `stub` extractor unless another is named, and the parity
embedding route without centring, since a live worker cannot centre on the journal's running mean (02 §6.3; only the
journal import binds the `parity` embedding profile). Run again, it changes nothing. With a source it then runs the
corpus loader in the ingestion image: the articles of a file of titles, or the text files of a directory, registered
through the ingestion API, processed and sealed into batches, which the pipeline grows into epochs. It prints the
corpus's profiles and the loader's answer; `GET /v1/corpora/<corpus_id>/progress` shows the rest.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-f", str(ROOT / "deploy" / "compose" / "compose.yaml")]
API = f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1"  # the proxy, as Compose publishes it
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
SERVICES = ("ingestion", "graph", "entity")  # the services whose default profile sets a corpus binds


def call(method: str, path: str, **kwargs: Any) -> Any:
    response = httpx.request(method, f"{API}{path}", headers=HEADERS, timeout=60, **kwargs)
    assert response.is_success, (method, path, response.status_code, response.text)
    return response.json()


def bind(corpus_id: str, extractor: str) -> dict[str, str]:
    """The corpus bound to one profile of every kind of the default sets: the profile ids by kind."""
    profiles = {}
    for service in SERVICES:
        for profile in json.loads((ROOT / f"services/{service}/src/ig_{service}/profiles.json").read_text("utf-8")):
            if profile["kind"] == "embedding":  # the parity route, vectors kept as the model gives them
                profile = profile | {"name": "live", "config": profile["config"] | {"centring": "none"}}
            if profile["kind"] != "extractor" or profile["name"] == extractor:  # the same content: the same id
                profiles[profile["kind"]] = str(call("POST", "/profiles", json=profile)["profile_id"])
    call("PUT", f"/corpora/{corpus_id}", json={"title": corpus_id, "profiles": profiles})
    return profiles


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus_id")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--titles", type=Path, help="a UTF-8 file of article titles, one a line")
    source.add_argument("--directory", type=Path, help="a directory of .txt and .md files")
    parser.add_argument("--extractor", default="stub", help="the extractor profile to bind: stub (default) or parity")
    parser.add_argument("--user-agent", help="sent to the article source by the loader; name a contact there")
    args = parser.parse_args()
    print(json.dumps({"corpus_id": args.corpus_id, "profiles": bind(args.corpus_id, args.extractor)}))
    if not (args.titles or args.directory):
        return 0
    path = (args.titles or args.directory).resolve()
    mount, inside = (path.parent, f"/source/{path.name}") if args.titles else (path, "/source")
    loader = ["python", "-m", "ig_ingestion.loader", "http://proxy:8080", args.corpus_id]
    loader += ["--titles" if args.titles else "--directory", inside]
    if args.user_agent:
        loader += ["--user-agent", args.user_agent]
    token = ["-e", f"IG_API_TOKEN={HEADERS['Authorization'].removeprefix('Bearer ')}"]
    run = [*COMPOSE, "run", "--rm", "--no-deps", *token, "-v", f"{mount}:/source:ro", "ingestion", *loader]
    return subprocess.run(run).returncode


if __name__ == "__main__":
    sys.exit(main())
