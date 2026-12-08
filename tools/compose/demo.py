"""Upload to map on the Compose project (12 §2, M-demo), run on the host:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run --no-project --with httpx python tools/compose/demo.py

It binds corpus `demo` as `m2.py` binds its corpus, with the analytics `demo` profile, the default passport profile and
the `packed` layout profile, so the navigation process lays the run out, and no `summary` profile. It stops the LLM
gateway's container, which neither part needs (06 §10 criterion 2), imports the recorded mentions and the reference
corpus, and starts the gateway again at its end; exit 1 on a difference. A second run on a stack this version has run
once imports nothing and checks again.

Its first part is the Stage 6 gate (plan WP6.9). It waits until the operations API shows the eighth epoch and a
succeeded run on it as the corpus's `last_run`: epochs published together are covered by one coalesced run (PL-53).
It then reads that run as navigation reads it, inside navigation's container: every active concept of the eighth
epoch in exactly one level-1 community, each of those in a level-2 community (05 §10 criterion 1), and the structural
health markers equal to `fixtures/reference/health.json` within each marker's tolerance (criterion 5). It prints the
run's communities by level, lineage events, supergraph markers and step times, and the analytics process's peak
resident memory.

Its second part is the Stage 7 gate (plan WP7.5). It waits until the newest passports event of each stream is at or
beyond that epoch and run (06 §10 criterion 1, as PL-58 reads it), then reads inside navigation's container that every
active concept of the corpus and every active community of the run has a passport, and no other node has one. It prints
the nodes and their passports by level and each refresh job type's time per node it updated. Where `IG_PASSPORT_SAMPLE`
names a file, it writes there the passports of the largest nodes of each level with the beginnings of their
representative chunks, for the owner's reading: they hold the corpus's text, so the file belongs outside the repository.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from typing import Any

from m2 import COMPOSE, FIXTURE, PROFILES, bind, call, epochs, loaded

CORPUS, RUN, PASSPORTS = "demo", "analytics.run.completed.v1", "description.passports.updated.v1"
GATEWAY, SAMPLE = "llm-gateway", os.environ.get("IG_PASSPORT_SAMPLE", "")
CHECK = """
import json, os, sys
import psycopg

run_id, corpus = sys.argv[1:]
with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    [(through, metrics)] = conn.execute(
        "SELECT e.through_batch_seq, r.metrics FROM analytics_api.runs_v1 r JOIN graph_api.epochs_v1 e"
        " ON e.corpus_id = r.corpus_id AND e.epoch = r.based_on_epoch WHERE r.run_id = %s AND r.status = 'succeeded'",
        (run_id,),
    ).fetchall()
    active = conn.execute(
        "SELECT concept_id FROM graph_api.concepts_v1 WHERE corpus_id = %s AND status = 'active'"
        " AND created_batch_seq <= %s ORDER BY 1",
        (corpus, through),
    ).fetchall()
    members = conn.execute(
        "SELECT m.concept_id, c.parent_id FROM analytics_api.community_members_v1 m"
        " JOIN analytics_api.communities_v1 c USING (run_id, community_id) WHERE m.run_id = %s ORDER BY 1",
        (run_id,),
    ).fetchall()
    markers = conn.execute(
        "SELECT marker, value FROM analytics_api.health_reports_v1 WHERE run_id = %s AND layer = 'structural'",
        (run_id,),
    ).fetchall()
once = [c for c, _ in members] == [c for (c,) in active] and all(parent is not None for _, parent in members)
print(json.dumps({"concepts": len(active), "once": once, "structural": dict(markers), "metrics": metrics}))
"""
PASSPORTED = """
import json, os, sys
import psycopg

run_id, corpus, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
NODES = (
    "SELECT 0, 'concept:' || concept_id, member_count FROM graph_api.concepts_v1"
    " WHERE corpus_id = %(corpus)s AND status = 'active'"
    " UNION ALL SELECT level, 'community:' || community_id, memberships FROM analytics_api.communities_v1"
    " WHERE run_id = %(run)s AND status = 'active' ORDER BY 3 DESC, 2"
)
with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    nodes = conn.execute(NODES, {"corpus": corpus, "run": run_id}).fetchall()
    passports = {
        node: parts
        for node, *parts in conn.execute(
            "SELECT node_ref, top_terms, top_entities, medoid_chunks FROM description_api.passports_v1"
            " WHERE corpus_id = %s",
            (corpus,),
        )
    }
    levels, sample = {}, {}
    for level, node, _ in nodes:
        held = levels.setdefault(level, [0, 0])
        held[0] += 1
        held[1] += node in passports
        shown = sample.setdefault(level, [])
        if node in passports and len(shown) < count:
            terms, entities, chunks = passports[node]
            ids = [c["chunk_id"] for c in chunks]
            text = dict(conn.execute(
                "SELECT chunk_id, left(text, 200) FROM ingestion_api.chunks_v1 WHERE chunk_id = ANY(%s)", (ids,)
            ).fetchall())
            shown.append({"node": node, "terms": [t["term"] for t in terms],
                          "entities": [e["form"] for e in entities], "chunks": [text.get(i, "") for i in ids]})
others = len(set(passports) - {node for _, node, _ in nodes})
print(json.dumps({"levels": levels, "others": others, "sample": sample}))
"""


def newest_run() -> dict[str, Any] | None:
    """The completion of the corpus's `last_run`, if it is on the corpus's last epoch."""
    corpus = call("GET", f"/corpora/{CORPUS}")
    found = next((run for run in epochs(CORPUS, RUN) if run["run_id"] == corpus["last_run"]), None)
    return found if found and found["based_on_epoch"] == corpus["last_epoch"] == 8 else None


def passported(run: dict[str, Any]) -> bool:
    """Whether the newest passports event of each stream is at or beyond the run's epoch and the run."""
    newest = {payload["scope"]: payload["basis"] for payload in epochs(CORPUS, PASSPORTS)}
    concepts, runs = newest.get("concepts", {}), newest.get("communities", {})
    return bool(concepts.get("epoch", 0) >= run["based_on_epoch"] and runs.get("run_id") == run["run_id"])


def per_node(job_type: str) -> str:
    """The succeeded jobs' time per node they updated."""
    jobs = call("GET", "/jobs", params={"corpus_id": CORPUS, "job_type": job_type, "status": "succeeded"})["items"]
    took = sum(
        (datetime.fromisoformat(j["finished_at"]) - datetime.fromisoformat(j["started_at"])).total_seconds()
        for j in jobs
    )
    nodes = sum((j["result"] or {}).get("nodes_updated", 0) for j in jobs)
    return f"{job_type}: {len(jobs)} jobs, {nodes} nodes, {1000 * took / max(nodes, 1):.1f} ms per node"


def inside(script: str, *args: str) -> Any:
    """`script` run by navigation's interpreter, as the API's role, `navigation_reader`; its JSON line."""
    command = [*COMPOSE, "exec", "-T", "navigation", "python", "-", *args]
    return json.loads(subprocess.run(command, input=script, capture_output=True, text=True, check=True).stdout)


def waited(found: Any, *args: Any) -> Any:
    """`found(*args)` once it is true, within 20 minutes, else None."""
    started = time.monotonic()
    while not (value := found(*args)) and time.monotonic() - started < 1200:
        time.sleep(5)
    return value or None


def communities() -> tuple[bool, dict[str, Any] | None]:
    """The Stage 6 part: whether it differs, and the run."""
    run = waited(newest_run)
    if run is None:
        print("no succeeded run on the eighth epoch")
        return True, None
    read = inside(CHECK, run["run_id"], CORPUS)
    reference = json.loads((FIXTURE / "health.json").read_text(encoding="utf-8"))["markers"]
    differs = not read["once"]
    print(f"run {run['run_id']} on epoch {run['based_on_epoch']}: {read['concepts']} active concepts, each in one")
    print(f"level-1 community within one level-2 community: {read['once']}\n")
    print("| structural marker | run | reference | |\n|---|---:|---:|---|")
    for marker, expected in reference.items():
        got = read["structural"].get(marker)
        same = got is not None and abs(got - expected["value"]) <= expected["tolerance"]
        differs |= not same
        print(f"| {marker} | {got} | {expected['value']} | {'equal' if same else 'DIFFERS'} |")
    metrics = read["metrics"]
    print(f"\ncommunities by level: {run['communities_by_level']}; lineage: {run['lineage']}")
    supergraph = ("edges", "edges_semantic", "edges_entity", "components", "isolated_concepts")
    print("supergraph: " + ", ".join(f"{name} {metrics[name]}" for name in supergraph))
    print("seconds: " + ", ".join(f"{step} {value}" for step, value in metrics["seconds"].items()))
    print(f"the analytics process's peak resident memory: {metrics['peak_rss_bytes'] / 2**20:.0f} MiB")
    return differs, run


def passports(run: dict[str, Any]) -> bool:
    """The Stage 7 part: whether it differs."""
    if not waited(passported, run):
        print("\nthe passports did not reach the run")
        return True
    read = inside(PASSPORTED, run["run_id"], CORPUS, "5")
    print("\n| level | active nodes | with a passport |\n|---:|---:|---:|")
    for level, (nodes, held) in sorted(read["levels"].items()):
        print(f"| {level} | {nodes} | {held} |")
    print(f"passports of other nodes: {read['others']}")
    for job_type in ("description.refresh_concepts", "description.refresh_communities"):
        print(per_node(job_type))
    if SAMPLE:
        with open(SAMPLE, "w", encoding="utf-8") as handle:
            json.dump(read["sample"], handle, ensure_ascii=False, indent=1)
    return read["others"] > 0 or any(nodes != held for nodes, held in read["levels"].values())


def main() -> int:
    services = (*PROFILES, "analytics", "description", "navigation")
    bind(CORPUS, "the reference corpus, both layers, communities and passports", services)
    subprocess.run([*COMPOSE, "stop", GATEWAY], check=True)
    try:
        loaded(CORPUS)
        differs, run = communities()
        return int(run is None or passports(run) | differs)
    finally:
        subprocess.run([*COMPOSE, "start", GATEWAY], check=True)


if __name__ == "__main__":
    sys.exit(main())
