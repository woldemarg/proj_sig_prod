"""The first run on the Compose project (11 §10; plan R3.4, the Stage R3 gate): the start page's walk through the API,
run on the host, on a new deployment:

    docker compose -f deploy/compose/compose.yaml down -v
    docker compose -f deploy/compose/compose.yaml -f deploy/compose/first_run.yaml up --wait --build
    uv run --no-project --with httpx python tools/compose/first_run.py

On an empty database it does what a person does on the start page:
- the corpora's list is empty, and the deployment's demonstrations are listed, the live one as one it can load (PL-190);
- the administrator creates corpus `demo` without profiles, so that it binds the deployment's defaults (PL-98), its
  extractor under the entity types of that demonstration (PL-134), which its extractions then run under;
- an operator loads a few titles, which the override's stand-in source answers (`submissions:load`, PL-99);
- a reader follows the load as the page does, through the corpus's record in the list, its newest submission and
  its status, until the load's job has succeeded, the map of its run is served, the pre-warm is done and the corpus
  is settled;
- each article was sealed as its own batch when it was ready (PL-105; the override's batch holds one chunk), each epoch
  asked for a run and the coalescing kept them to at most one a batch, the last on the epoch of its last batch (PL-106);
  one pre-warm (PL-107); the map has nodes.

Then every running container goes down and comes up again, as after the host's restart: the stack comes back, the
corpus is listed, its map is still served and no job is added (decision 14). A failed check exits non-zero.
"""

import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[2]
FILES = ("compose.yaml", "first_run.yaml")
COMPOSE = ["docker", "compose", *(arg for name in FILES for arg in ("-f", str(ROOT / "deploy" / "compose" / name)))]
API = f"{os.environ.get('IG_API_URL', 'http://127.0.0.1:8080')}/v1"  # the proxy, as Compose publishes it
ROLES = ("admin", "operator", "reader")
TOKENS = {role: os.environ.get(f"IG_PROXY_TOKEN_{role.upper()}", f"dev-{role}") for role in ROLES}
CORPUS, TITLES = "demo", ["Alpha", "Beta", "Gamma", "Delta"]
DEADLINE = 900  # seconds for a load to reach a settled corpus; the stub stack takes about a minute
RUN, PREWARM = "analytics.detect_communities", "description.prewarm"


def call(role: str, method: str, path: str, **kwargs: Any) -> Any:
    """The API's answer to `role`, which must be a success."""
    headers = {"Authorization": f"Bearer {TOKENS[role]}"}
    response = httpx.request(method, f"{API}{path}", headers=headers, timeout=60, **kwargs)
    assert response.is_success, (method, path, response.status_code, response.text)
    return response.json() if response.content else None


def shown() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """What the start page reads of the corpus: its record in the list, its newest submission, its status."""
    [record] = [corpus for corpus in call("reader", "GET", "/corpora")["items"] if corpus["corpus_id"] == CORPUS]
    [newest] = call("reader", "GET", f"/corpora/{CORPUS}/submissions", params={"limit": 1})["items"]
    return record, newest, call("reader", "GET", f"/corpora/{CORPUS}/status")


def jobs() -> list[dict[str, Any]]:
    """Every job of the corpus, in enqueue order: the walk's few dozen fit one page."""
    page = call("operator", "GET", "/jobs", params={"corpus_id": CORPUS, "limit": 500})
    assert page["next_cursor"] is None, "the corpus has more jobs than a page holds"
    items: list[dict[str, Any]] = page["items"]
    return items


def loaded() -> bool:
    """Whether the load has ended as the page sees it, with its run's map served, pre-warmed and nothing left to do."""
    record, newest, status = shown()
    job = newest["job"]
    print(
        f"load {job['status']}, documents {newest['documents']} of {newest['declared_documents']}, batch"
        f" {record['last_sealed_batch']}, epoch {record['last_epoch']}, map {status['map_state']}",
        flush=True,
    )
    assert job["status"] in ("queued", "running", "succeeded"), job
    every = jobs()
    assert not (dead := [j for j in every if j["status"] == "dead"]), dead  # a dead job blocks its key: nothing follows
    done = {j["job_type"] for j in every if j["status"] == "succeeded"}
    busy = any(j["status"] in ("queued", "running") for j in every)
    return job["status"] == "succeeded" and status["map_state"] == "served" and {RUN, PREWARM} <= done and not busy


def restarted() -> None:
    """Every running container down, then up again in no order, and the stack healthy by itself. The ones that run once
    have ended and are not among them: Docker does not start those after the host's restart either."""

    def run(*command: str) -> str:
        done = subprocess.run(command, capture_output=True, text=True)
        assert done.returncode == 0, (command, done.stdout[-4000:], done.stderr[-4000:])
        return done.stdout

    running = run(*COMPOSE, "ps", "--quiet").split()
    run("docker", "stop", *running)
    run("docker", "start", *running)
    run(*COMPOSE, "up", "--detach", "--wait", "--no-build")


def main() -> int:
    assert call("reader", "GET", "/corpora")["items"] == [], "the walk needs an empty database"
    demonstrations = {one["name"]: one for one in call("reader", "GET", "/demonstrations")["items"]}
    live = demonstrations["wiki-150"]
    assert live["unavailable"] is None and live["card"]["source"] == "articles", live
    types = live["card"]["entity_types"]  # as the page sends them
    call("admin", "PUT", f"/corpora/{CORPUS}", json={"title": "Demonstration", "entity_types": types})
    looked = call("reader", "GET", f"/corpora/{CORPUS}/status/entity-types")
    assert looked["labels"] == [entity["label"] for entity in types["entities"]], looked
    call("operator", "POST", f"/corpora/{CORPUS}/submissions:load", json={"label": "first run", "titles": TITLES})
    started = time.monotonic()
    while not loaded():
        assert time.monotonic() - started < DEADLINE, f"no settled corpus with a served map within {DEADLINE} s"
        time.sleep(3)
    print(f"loaded in {time.monotonic() - started:.0f} s")
    record, newest, status = shown()
    result = newest["job"]["result"]
    assert (result["documents"], result["skipped"], newest["documents"]) == (len(TITLES), 0, {"ready": len(TITLES)})
    assert (record["last_sealed_batch"], status["run_id"]) == (result["batches"][-1], record["last_run"]), record
    assert len(result["batches"]) == len(TITLES), result  # an article's one chunk fills the override's batch
    mapped = call("reader", "GET", f"/corpora/{CORPUS}/map")
    assert mapped["nodes"], "the served map has no node"
    before = jobs()
    counted = Counter(job["job_type"] for job in before)
    runs = [job for job in before if job["job_type"] == RUN]  # in enqueue order: the newest asks last
    extracted = {job["profile_id"] for job in before if job["job_type"] == "entity.extract"}
    assert extracted == {looked["extractor_profile"]}, extracted
    assert counted[PREWARM] == 1 and 1 <= len(runs) <= len(result["batches"]), counted
    events = call("operator", "GET", f"/jobs/{runs[-1]['job_id']}")["events"]  # a run works through the newest epoch
    [ran] = [event["payload"] for event in events if event["event_type"] == "analytics.run.completed.v1"]
    assert (status["lag"], ran["run_id"], ran["based_on_epoch"]) == (0, record["last_run"], record["last_epoch"]), ran
    print(
        f"{len(before)} jobs; {len(runs)} runs, the last on epoch {record['last_epoch']}, and one pre-warm;"
        f" batches sealed: {len(result['batches'])}; nodes at the map's top level: {len(mapped['nodes'])}"
    )
    restarted()
    time.sleep(10)  # a job a restart would wrongly start is enqueued within the scheduler's first rounds
    record, newest, status = shown()
    after = jobs()
    assert status["map_state"] == "served" and newest["job"]["status"] == "succeeded", (status, newest)
    assert [job["job_id"] for job in after] == [job["job_id"] for job in before], "a restart added a job"
    print("restarted: the corpus is listed, its map served, and no job was added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
