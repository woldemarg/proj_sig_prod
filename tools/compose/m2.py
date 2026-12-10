"""The Stage 3 gate on the Compose project (12 Stage 3; plan WP3.12), run on the host:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run python tools/compose/m2.py

It binds corpus `dual` to every parity profile through the operations API (chunking, embedding, growth, the `parity`
extractor, the `exact` resolution and the structural `absolute` caps), imports the recorded mentions with the entity
image (`python -m ig_entity.mentions`), then the reference corpus with the ingestion image, and waits until the
operations API shows the eighth epoch. The entity worker holds the `stub` model: it extracts nothing, since every
text has its row (plan WP3.4). Every epoch's latent counts must equal the image's reference run (`pinned.json`), and
its structural counts the prototype's after the same batch (`entities.json`). With `IG_REFERENCE_JOURNAL` (locally)
both imports take the journal's texts and mention cache, the name layer exists, and the last epoch's
`names_bridging`, the entities whose name form bridges, must equal the prototype's 815; from the text-free fixture
(CI) a name never meets a text. It prints a Markdown table of the
counts and of each batch's growth, resolution and build time, and each worker process's peak resident memory; exit
1 on a difference. A second run on the same stack imports nothing and checks again.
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
API, CORPUS = f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1", "dual"  # the proxy
HEADERS = {"Authorization": f"Bearer {os.environ.get('IG_API_TOKEN', 'dev-admin')}"}  # the proxy's admin token
JOURNAL = os.environ.get("IG_REFERENCE_JOURNAL", "")
PROFILES = ("ingestion", "graph", "entity")
LATENT = {"concepts": "concepts", "memberships": "memberships", "related_to_edges": "relations"}  # epoch: reference
STRUCTURAL = ("anchors", "singleton_anchors", "hub_anchors", "bridging_anchors", "attachments", "comention_edges")
TIMED = {"growth": "graph.grow_latent", "resolution": "entity.resolve", "build": "graph.build_structural"}


def call(method: str, path: str, **kwargs: Any) -> Any:
    response = httpx.request(method, f"{API}{path}", headers=HEADERS, timeout=60, **kwargs)
    assert response.is_success, (method, path, response.status_code, response.text)
    return response.json()


def epochs(corpus: str = CORPUS, event_type: str = "graph.epoch.published.v1") -> list[dict[str, Any]]:
    """The payloads of the corpus's events of a type, its published epochs by default, in event order."""
    payloads, after = [], 0
    while after is not None:
        page = call("GET", f"/corpora/{corpus}/events", params={"after_seq": after, "limit": 500})
        payloads += [e["payload"] for e in page["items"] if e["event_type"] == event_type]
        after = page["next_after_seq"]
    return payloads


def bind(
    corpus: str, title: str, services: tuple[str, ...] = PROFILES, instead: dict[str, dict[str, Any]] | None = None
) -> None:
    """The corpus bound to every profile of the services' default sets, the `parity` extractor among them, and no
    `summary` profile: passports need no model (06 §10 criterion 2), and summaries are Stage 8's. A profile of
    `instead` takes the place of the sets' of its kind."""
    profiles = {
        kind: call("POST", "/profiles", json=profile)["profile_id"] for kind, profile in (instead or {}).items()
    }
    for service in services:
        for profile in json.loads(
            (ROOT / f"services/{service}/src/ig_{service}/profiles.json").read_text(encoding="utf-8")
        ):
            kind = profile["kind"]  # of the extractors, `parity` only: the same content gets the same id
            if kind not in profiles and kind != "summary" and (kind != "extractor" or profile["name"] == "parity"):
                profiles[kind] = call("POST", "/profiles", json=profile)["profile_id"]
    call("PUT", f"/corpora/{corpus}", json={"title": title, "profiles": profiles})


def imported(service: str, *command: str) -> None:
    """`command` run once in the service's image, the fixture mounted and, if set, the journal."""
    mounts = ["-v", f"{FIXTURE}:/fixture:ro"]
    if JOURNAL:
        mounts += ["-v", f"{Path(JOURNAL).resolve()}:/journal:ro", "-e", "IG_REFERENCE_JOURNAL=/journal"]
    subprocess.run([*COMPOSE, "run", "--rm", "--no-deps", *mounts, service, *command], check=True)


def took(job: dict[str, Any]) -> float:
    """A finished job's run time, in seconds."""
    return (datetime.fromisoformat(job["finished_at"]) - datetime.fromisoformat(job["started_at"])).total_seconds()


def seconds(job_type: str) -> dict[str, float]:
    """Each succeeded job's run time, by batch."""
    jobs = call("GET", "/jobs", params={"corpus_id": CORPUS, "job_type": job_type, "status": "succeeded"})
    return {job["scope"]["id"]: took(job) for job in jobs["items"]}


def loaded(corpus: str) -> None:
    """The recorded mentions, then the reference corpus imported into `corpus`."""
    imported("entity", "python", "-m", "ig_entity.mentions", "/fixture")  # before the first seal (03 §5)
    imported("ingestion", "python", "-m", "ig_ingestion.journal", corpus, "/fixture")


def main() -> int:
    bind(CORPUS, "the reference corpus, both layers")
    started = time.monotonic()
    loaded(CORPUS)
    while len(published := epochs()) < 8 and time.monotonic() - started < 1200:
        time.sleep(5)

    timed = {name: seconds(job_type) for name, job_type in TIMED.items()}
    latent = json.loads((FIXTURE / "pinned.json").read_text(encoding="utf-8"))["batches"]
    reference = json.loads((FIXTURE / "entities.json").read_text(encoding="utf-8"))
    columns = ["epoch", *LATENT.values(), *STRUCTURAL, "names_bridging", "reference", *(f"{n}, s" for n in TIMED)]
    print("| " + " | ".join(columns) + " |")
    print("|" + "|".join("---" if column == "reference" else "---:" for column in columns) + "|")
    differs = len(published) != len(latent)
    for seq, (epoch, grown, built) in enumerate(zip(published, latent, reference["batches"], strict=False), start=1):
        got = [epoch["counts"][key] for key in [*LATENT, *STRUCTURAL]]
        same = got == [grown[name] for name in LATENT.values()] + [built[key] for key in STRUCTURAL]
        same &= (epoch["epoch"], epoch["cause"], epoch["through_batch_seq"]) == (seq, "batch", seq)
        if JOURNAL and seq == len(latent):  # the name layer needs the texts
            same &= epoch["counts"]["names_bridging"] == reference["names"]["names_bridging"]
        differs |= not same
        took = [f"{timed[name][str(seq)]:.1f}" for name in TIMED]
        cells = (seq, *got, epoch["counts"]["names_bridging"], "equal" if same else "DIFFERS", *took)
        print("| " + " | ".join(str(cell) for cell in cells) + " |")
    print(f"\n{len(published)} epochs; the name layer from the {'journal' if JOURNAL else 'text-free fixture'}")
    for service in ("graph", "entity"):  # the process is the container's
        status = [*COMPOSE, "exec", "-T", service, "grep", "VmHWM", "/proc/1/status"]
        peak = int(subprocess.run(status, capture_output=True, text=True, check=True).stdout.split()[1])  # kB
        print(f"the {service} process's peak resident memory: {peak / 1024:.0f} MiB")
    return int(differs)


if __name__ == "__main__":
    sys.exit(main())
