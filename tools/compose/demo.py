"""Upload to map on the Compose project (12 §2, M-demo), run on the host:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run --no-project --with httpx python tools/compose/demo.py

Its first part is the Stage 6 gate (plan WP6.9). It binds corpus `demo` as `m2.py` binds its corpus, and the analytics
`demo` profile too, imports the recorded mentions and the reference corpus, and waits until the operations API shows
the eighth epoch and a succeeded run on it as the corpus's `last_run`: epochs published together are covered by one
coalesced run (PL-53). It then reads that run as navigation reads it, inside navigation's container: every active
concept of the eighth epoch in exactly one level-1 community, each of those in a level-2 community (05 §10 criterion
1), and the structural health markers equal to `fixtures/reference/health.json` within each marker's tolerance
(criterion 5). It prints the run's communities by level, lineage events, supergraph markers and step times, and the
analytics process's peak resident memory; exit 1 on a difference. A second run on the same stack imports nothing and
checks again.
"""

import json
import subprocess
import sys
import time
from typing import Any

from m2 import COMPOSE, FIXTURE, PROFILES, bind, call, epochs, loaded

CORPUS, RUN = "demo", "analytics.run.completed.v1"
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


def newest_run() -> dict[str, Any] | None:
    """The completion of the corpus's `last_run`, if it is on the corpus's last epoch."""
    corpus = call("GET", f"/corpora/{CORPUS}")
    found = next((run for run in epochs(CORPUS, RUN) if run["run_id"] == corpus["last_run"]), None)
    return found if found and found["based_on_epoch"] == corpus["last_epoch"] == 8 else None


def main() -> int:
    bind(CORPUS, "the reference corpus, both layers and communities", (*PROFILES, "analytics"))
    started = time.monotonic()
    loaded(CORPUS)
    while (run := newest_run()) is None and time.monotonic() - started < 1200:
        time.sleep(5)
    if run is None:
        print("no succeeded run on the eighth epoch")
        return 1
    inside = [*COMPOSE, "exec", "-T", "navigation", "python", "-", run["run_id"], CORPUS]
    read = json.loads(subprocess.run(inside, input=CHECK, capture_output=True, text=True, check=True).stdout)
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
    return int(differs)


if __name__ == "__main__":
    sys.exit(main())
