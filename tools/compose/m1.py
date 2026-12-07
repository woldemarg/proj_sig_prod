"""The M1 demonstration on the Compose project (12 §6; plan WP2.4), run on the host:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run python tools/compose/m1.py

It binds corpus `reference` to the parity profiles through the operations API, imports the text-free fixture with the
ingestion image (`python -m ig_ingestion.journal`), and waits until the operations API shows the eighth epoch, grown
by the scheduler, the queue and the graph worker. Every epoch's counts must equal the image's reference run
(`fixtures/reference/pinned.json`, the environment the graph image pins). It prints a Markdown table of the counts and
of each batch's growth time, and the graph process's peak resident memory; exit 1 on a difference. A second run on
the same stack imports nothing and checks again.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "fixtures" / "reference"
COMPOSE = ["docker", "compose", "-f", str(ROOT / "deploy" / "compose" / "compose.yaml")]
API, CORPUS = f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1", "reference"  # the proxy
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
PROFILES = ("services/ingestion/src/ig_ingestion/profiles.json", "services/graph/src/ig_graph/profiles.json")
COUNTS = {"concepts": "concepts", "memberships": "memberships", "related_to_edges": "relations"}  # epoch: reference


def call(method: str, path: str, **kwargs: Any) -> Any:
    response = httpx.request(method, f"{API}{path}", headers=HEADERS, timeout=60, **kwargs)
    assert response.is_success, (method, path, response.status_code, response.text)
    return response.json()


def epochs() -> list[dict[str, Any]]:
    """The payloads of the corpus's published epochs, in event order."""
    payloads, after = [], 0
    while after is not None:
        page = call("GET", f"/corpora/{CORPUS}/events", params={"after_seq": after, "limit": 500})
        payloads += [e["payload"] for e in page["items"] if e["event_type"] == "graph.epoch.published.v1"]
        after = page["next_after_seq"]
    return payloads


def main() -> int:
    profiles = {
        profile["kind"]: call("POST", "/profiles", json=profile)["profile_id"]  # the same content: the same id
        for name in PROFILES
        for profile in json.loads((ROOT / name).read_text(encoding="utf-8"))
        if profile["kind"] != "structural"  # the corpus is latent-only: no entity profile, so no structural layer
    }
    call("PUT", f"/corpora/{CORPUS}", json={"title": "the reference corpus", "profiles": profiles})
    started = time.monotonic()
    mount = ["-v", f"{FIXTURE}:/fixture:ro"]
    importer = ["ingestion", "python", "-m", "ig_ingestion.journal", CORPUS, "/fixture"]
    subprocess.run([*COMPOSE, "run", "--rm", "--no-deps", *mount, *importer], check=True)
    while len(published := epochs()) < 8 and time.monotonic() - started < 1200:
        time.sleep(5)
    jobs = call("GET", "/jobs", params={"corpus_id": CORPUS, "job_type": "graph.grow_latent", "status": "succeeded"})
    seconds = {
        job["scope"]["id"]: datetime.fromisoformat(job["finished_at"]) - datetime.fromisoformat(job["started_at"])
        for job in jobs["items"]
    }
    reference = json.loads((FIXTURE / "pinned.json").read_text(encoding="utf-8"))["batches"]
    print("| epoch | through batch | concepts | memberships | relations | reference | growth, s |")
    print("|---:|---:|---:|---:|---:|---|---:|")
    differs = len(published) != len(reference)
    for seq, (epoch, wanted) in enumerate(zip(published, reference, strict=False), start=1):
        got = [epoch["counts"][key] for key in COUNTS]
        same = got == [wanted[name] for name in COUNTS.values()]
        same &= (epoch["epoch"], epoch["cause"], epoch["through_batch_seq"]) == (seq, "batch", seq)
        differs |= not same
        took = seconds[str(epoch["through_batch_seq"])].total_seconds()
        cells = (epoch["epoch"], epoch["through_batch_seq"], *got, "equal" if same else "DIFFERS", f"{took:.1f}")
        print("| " + " | ".join(str(cell) for cell in cells) + " |")
    status = [*COMPOSE, "exec", "-T", "graph", "grep", "VmHWM", "/proc/1/status"]  # the process is the container's
    peak = int(subprocess.run(status, capture_output=True, text=True, check=True).stdout.split()[1])  # kB
    print(f"\n{len(published)} epochs; the graph process's peak resident memory: {peak / 1024:.0f} MiB")
    return int(differs)


if __name__ == "__main__":
    sys.exit(main())
