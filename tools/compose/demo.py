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

Its third part is the Stage 9 gate (plan WP9.8), with the gateway still stopped (07 §10 criterion 5). It waits until
the corpus's status serves the run's map, then walks 07 §10's end-to-end row through the API as a reader: the map from
its top level down to the largest concept, a representative chunk of it, an entity of that chunk to a concept in
another level-1 community, a lexical and a hybrid search for the concept's first term, and two hops from the concept;
every answer within the API's bounds (criterion 3). It prints the map's response time by level, the layout's build
time and one and two hops' expansion in SQL from 100 concepts, a first pass and a repeated one. The reader's token
is the one `IG_PROXY_TOKEN_READER` names, as for the proxy (`dev-reader` by default).

With `--live <titles file>...` it runs the live upload (plan WP9.7, decisions 26 to 30) in a Compose project of its own,
with `demo.yaml` over the base file:

    COMPOSE_PROJECT_NAME=<project> IG_PROXY_PORT=18080 IG_POSTGRES_PORT=15432 IG_API_URL=http://127.0.0.1:18080 \
        IG_HOST_PYTHON=<interpreter> IG_QWEN3_MODEL=<model directory> \
        uv run --no-project --with httpx python tools/compose/demo.py --live fixtures/reference/titles.txt

The reference articles' titles, as above, or with `tools/live/titles.txt` after them, about 150 articles. It refuses
to run without a project name of its own, or with `IG_API_URL` on another port than `IG_PROXY_PORT`, so that it never
reaches the working stack, and while a server answers on the Qwen3 server's port.

`IG_HOST_PYTHON` names an interpreter with the entity service's `model` extra and a GPU, and the embeddings server's
packages; `IG_QWEN3_MODEL` the Qwen3 embedding model's directory; `IG_LIVE_WORK` the folder of its working files, which
hold the corpus's text (a new temporary one by default). It starts the host's Qwen3 server, then the stack, and binds
corpus `live` to the `qwen3` embedding and growth profiles (the services' `live.json`). It uploads
the titles in two halves. For each it holds the entity and analytics processes, uploads and seals the half, extracts
its texts on the host while the Qwen3 server is stopped (one model on the GPU), imports the mentions, then starts the
entity process and, once the newest epoch reaches the half's last batch, the analytics process, so that the half is one
run. It prints each half's counts, run and lineage, the summaries the passports event staled and the served run, then
resolves each community the second run merged or split to its successors (criterion 4) and walks the live map as
above; exit 1 if any of it fails. The Qwen3 server keeps running for search's questions. If it stops on the way, it
stops the Qwen3 server too, and the project is removed (`down -v`) before another run. The server listens on the
host's loopback, which Docker Desktop's `host.docker.internal` reaches and a Linux engine's bridge address does not.

With `IG_DEMO_ROUTES=gateway.live-chat.json` and the provider's variables (`COMPOSE_ENV_FILES`, which `--live`'s own
`up` reads), the live upload also binds the default `summary` profile from the start (plan WP8.9): each part is a
phase of the request budget below and ends with its run's pre-warm, and the second part reports the summaries it
staled. Then no node that is no longer `active` may show a current summary (06 §10 criterion 3). The gateway keeps
answering the map's readers afterwards; their requests reach the ledger by hand, from the gateway's counters.

With `--model` it writes the reference corpus's summaries with the chat provider (plan WP8.8, decisions 23 and 26), in
a Compose project of its own that is started with `demo.yaml` over the base file, the routes file `gateway.chat.json`
and the provider's variables (`env.sample`) in a file `--env-file` names:

    COMPOSE_PROJECT_NAME=<project> IG_PROXY_PORT=18080 IG_POSTGRES_PORT=15432 IG_DEMO_ROUTES=gateway.chat.json \
        docker compose --env-file <file> -f deploy/compose/compose.yaml -f deploy/compose/demo.yaml up --wait --build
    COMPOSE_PROJECT_NAME=<project> IG_PROXY_PORT=18080 IG_API_URL=http://127.0.0.1:18080 \
        IG_REFERENCE_JOURNAL=<journal> IG_REQUEST_LEDGER=<file> \
        uv run --no-project --with httpx python tools/compose/demo.py --model

It binds corpus `demo` as above and to the default `summary` profile, holds the analytics process while it imports the
recorded mentions and the reference corpus with its texts, and starts it once the newest epoch reaches the last batch,
so that the load is one run and one pre-warm. It prints the pre-warm's time, the summaries it stored and the provider's
tokens per summary, and how many of the served map's top-level circles show a title. It then streams through the proxy
as a reader the summaries of the 13 largest concepts without one, five one at a time and eight at once, and those of
five pre-warmed nodes under an adaptive-thinking profile (route `summary_adaptive`, a larger output cap) and again under
the default one. It prints the seconds to each stream's first text and to its end, beside the gateway's own seconds to
the provider's first text for the same requests, the tokens, lengths and links per summary, and the gateway's counters
by chat route. Where `IG_SUMMARY_SAMPLE` names a file, it writes there every summary and the five nodes' summaries under
both settings, for the owner's reading: they hold the corpus's text. `IG_REQUEST_LEDGER` names the milestone's request
ledger, a tab-separated file outside the repository with the header `date phase requests note`, which the tool writes
into an empty ledger; it ends the run before any request if the first line is another. Before each request a phase
makes, before the eight it asks at once, and while the pre-warm runs, the tool ends the run if the ledger's total, the
requests the gateway took in the phase and those it is about to make would pass the milestone's budget of 4,000 (PL-93):
the request that reaches it is made, the next is not. Each phase adds those requests to the ledger, also when it fails,
after stopping the description process so that no generation starts after the count. The gateway is stopped at the end,
so that no model answers behind the map; exit 1 if a stream did not end with `done`, or if a node that is no longer
`active` shows a current summary (06 §10 criterion 3).
"""

import contextlib
import csv
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from m2 import API, COMPOSE, FIXTURE, HEADERS, JOURNAL, PROFILES, ROOT, bind, call, epochs, loaded, took

sys.path.insert(0, str(ROOT / "tools" / "live"))
from live import profile  # noqa: E402 - the live tools' folder is not this one

CORPUS, RUN, PASSPORTS = "demo", "analytics.run.completed.v1", "description.passports.updated.v1"
GATEWAY, SAMPLE = "llm-gateway", os.environ.get("IG_PASSPORT_SAMPLE", "")
LIVE, LIVE_CORPUS = [*COMPOSE, "-f", str(ROOT / "deploy" / "compose" / "demo.yaml")], "live"
HOST, QWEN3 = os.environ.get("IG_HOST_PYTHON", ""), "http://127.0.0.1:8090/health"  # the host's model interpreter
SEALED, COUNTS = "ingestion.batch.sealed.v1", ("concepts", "related_to_edges", "anchors", "comention_edges")
SERVERS: list[subprocess.Popen[bytes]] = []  # the Qwen3 servers started, the newest last
READER = {"Authorization": f"Bearer {os.environ.get('IG_PROXY_TOKEN_READER', 'dev-reader')}"}
NODES, EDGES = 200, 1000  # the navigation API's bounds of an answer (07 §9, §10 criterion 3)
WITHIN: list[bool] = []  # whether each answer `read` got was within them
PREWARM, GENERATED = "description.prewarm", "description.summaries.generated.v1"
DESCRIPTION = ROOT / "services/description/src/ig_description/profiles.json"
SERVICES = (*PROFILES, "analytics", "description", "navigation")  # whose default profile sets a corpus binds
LEDGER, BUDGET = os.environ.get("IG_REQUEST_LEDGER", ""), 4000  # the milestone's model requests (PL-93)
HEADER = ("date", "phase", "requests", "note")  # the ledger's first line, tab-separated
CHAT, SUMMARIES = ("summary", "summary_adaptive"), os.environ.get("IG_SUMMARY_SAMPLE", "")
METRICS = "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8080/metrics').read().decode())"
WRITTEN = """
import json, os, sys
import psycopg

FIELDS = ("node", "level", "size", "state", "origin", "title", "text", "links", "usage", "error", "profile")
with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    rows = conn.execute(
        "SELECT p.node_ref, coalesce(c.level, 0), coalesce(c.memberships, k.member_count), s.state, s.origin, s.title,"
        " s.text, s.links, s.usage, s.error, s.summary_profile FROM description_api.passports_v1 p"
        " LEFT JOIN description.summaries s ON (s.corpus_id, s.node_ref) = (p.corpus_id, p.node_ref)"
        " LEFT JOIN graph_api.concepts_v1 k ON 'concept:' || k.concept_id = p.node_ref"
        " LEFT JOIN (analytics_api.communities_v1 c JOIN analytics_api.runs_v1 r ON r.run_id = c.run_id AND r.current)"
        "  ON (r.corpus_id, 'community:' || c.community_id) = (p.corpus_id, p.node_ref)"
        " WHERE p.corpus_id = %s ORDER BY 2 DESC, 3 DESC, 1",
        (sys.argv[1],),
    ).fetchall()
print(json.dumps([dict(zip(FIELDS, row)) for row in rows], default=str))
"""
SUMMARISED = """
import json, os, sys
import psycopg

with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    rows = conn.execute(
        "SELECT node_ref, state FROM description_api.summaries_v1 WHERE corpus_id = %s ORDER BY 1", (sys.argv[1],)
    ).fetchall()
print(json.dumps(dict(rows)))
"""
EXPANSION = """
import json, os, random, sys, time
import psycopg
from ig_navigation import expand

corpus, run = sys.argv[1:]
named = {"corpus": corpus, "types": ["concept"], "relations": list(expand.RELATIONS), "all": False, "fanout": 200,
         "rows": expand.ROWS, "run": run, "links": list(expand.LINKS.values())}
with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    ids = [i for (i,) in conn.execute(
        "SELECT concept_id FROM graph_api.concepts_v1 WHERE corpus_id = %s AND status = 'active' ORDER BY 1", (corpus,)
    )]
    seeds, times = random.Random(7).sample(ids, min(100, len(ids))), {}
    for done in ("first", "repeated"):
        for hops in (1, 2):
            for seed in seeds:
                started = time.perf_counter()
                conn.execute(expand.WALK, named | {"ids": [seed], "hops": hops}).fetchall()
                walked = f"{hops} hop{'s' * (hops > 1)}, {done}"
                times.setdefault(walked, []).append(1000 * (time.perf_counter() - started))
print(json.dumps(times))
"""
SUCCESSORS = """
import json, os, sys
import psycopg

with psycopg.connect(os.environ["IG_DATABASE_URL"]) as conn:
    rows = conn.execute(
        "SELECT event, from_ids, to_ids FROM analytics_api.lineage_v1"
        " WHERE run_id = %s AND event IN ('merge', 'split')",
        (sys.argv[1],),
    ).fetchall()
print(json.dumps(rows))
"""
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


def newest_run(corpus_id: str = CORPUS, epoch: int = 8) -> dict[str, Any] | None:
    """The completion of the corpus's `last_run`, if it is on the corpus's last epoch, `epoch`."""
    corpus = call("GET", f"/corpora/{corpus_id}")
    found = next((run for run in epochs(corpus_id, RUN) if run["run_id"] == corpus["last_run"]), None)
    return found if found and found["based_on_epoch"] == corpus["last_epoch"] == epoch else None


def passported(run: dict[str, Any], corpus: str = CORPUS) -> bool:
    """Whether the newest passports event of each stream is at or beyond the run's epoch and the run."""
    newest = {payload["scope"]: payload["basis"] for payload in epochs(corpus, PASSPORTS)}
    concepts, runs = newest.get("concepts", {}), newest.get("communities", {})
    return bool(concepts.get("epoch", 0) >= run["based_on_epoch"] and runs.get("run_id") == run["run_id"])


def per_node(job_type: str) -> str:
    """The succeeded jobs' time per node they updated."""
    jobs = call("GET", "/jobs", params={"corpus_id": CORPUS, "job_type": job_type, "status": "succeeded"})["items"]
    seconds = sum(took(j) for j in jobs)
    nodes = sum((j["result"] or {}).get("nodes_updated", 0) for j in jobs)
    return f"{job_type}: {len(jobs)} jobs, {nodes} nodes, {1000 * seconds / max(nodes, 1):.1f} ms per node"


def inside(script: str, *args: str, service: str = "navigation") -> Any:
    """`script` run by a service's interpreter as its role, navigation's being the API's, `navigation_reader`; its
    JSON line."""
    command = [*COMPOSE, "exec", "-T", service, "python", "-", *args]
    done = subprocess.run(command, input=script, capture_output=True, text=True, check=True, timeout=300)
    return json.loads(done.stdout)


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


def served(run: dict[str, Any]) -> bool:
    """The Stage 9 part, with the gateway still stopped (07 §10 criterion 5): whether it differs."""
    status = waited(mapped, run, CORPUS)
    if status is None:
        print("\nthe run's map was not served")
        return True
    print(f"\nthe map: {status['map_state']}, run {status['run_id']}, layout {status['layout']}")
    differs = walk(CORPUS)
    measure(CORPUS, run["run_id"])
    return differs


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


def healthy() -> bool:
    """Whether the host's Qwen3 server answers."""
    try:
        with urllib.request.urlopen(QWEN3, timeout=2) as answer:
            return bool(answer.status == 200)
    except OSError:
        return False


def serve(work: Path) -> subprocess.Popen[bytes]:
    """The host's Qwen3 server, once it answers; it logs the texts it embeds in `work`."""
    command = [
        HOST,
        "-B",
        str(ROOT / "tools/retrieval/embedder.py"),
        os.environ["IG_QWEN3_MODEL"],
        str(work / "served.jsonl"),
    ]
    server = subprocess.Popen(command, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
    if not waited(lambda: server.poll() is not None or healthy()) or server.poll() is not None:
        server.terminate()  # a process that never answered leaves the GPU; one that exited is reaped
        server.wait(60)
        sys.exit("the Qwen3 server did not start")
    return server


def tool(work: Path, *args: str) -> Any:
    """`tools/live/live.py <args>`: `extract` in `IG_HOST_PYTHON`, the others in the entity image, which connects as
    the entity process does; its JSON line."""
    if args[0] == "extract":
        files = [str(work / name) for name in args[1:]]
        command = [HOST, "-B", str(ROOT / "tools/live/live.py"), "extract", *files]
    else:
        mounts = ["-v", f"{ROOT / 'tools/live'}:/repo/tools/live:ro", "-v", f"{work}:/work"]
        files = [f"/work/{name}" if name.endswith(".jsonl") else name for name in args[1:]]
        command = [
            *LIVE,
            "run",
            "--rm",
            "--no-deps",
            *mounts,
            "entity",
            "python",
            "/repo/tools/live/live.py",
            args[0],
            *files,
        ]
    done = subprocess.run(command, capture_output=True, text=True, env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1"})
    if done.returncode:
        sys.exit(f"live.py {args[0]}: {done.stderr.strip().splitlines()[-1:]}")
    return json.loads(done.stdout.splitlines()[-1])


def upload(work: Path, part: str, titles: list[str]) -> None:
    """The loader in the ingestion image, on the part's titles: registered, processed and sealed."""
    (work / part).write_text("\n".join(titles) + "\n", encoding="utf-8")
    loader = ["python", "-m", "ig_ingestion.loader", "http://proxy:8080", LIVE_CORPUS, "--titles", f"/source/{part}"]
    token = ["-e", f"IG_API_TOKEN={HEADERS['Authorization'].removeprefix('Bearer ')}"]
    subprocess.run(
        [*LIVE, "run", "--rm", "--no-deps", *token, "-v", f"{work}:/source:ro", "ingestion", *loader], check=True
    )


def reached(seq: int, corpus: str = LIVE_CORPUS) -> dict[str, Any] | None:
    """The corpus's newest epoch, once it reaches batch `seq`."""
    published = epochs(corpus)
    return published[-1] if published and published[-1]["through_batch_seq"] >= seq else None


def mapped(run: dict[str, Any], corpus: str = LIVE_CORPUS) -> dict[str, Any] | None:
    """The corpus's status, once its map is the run's."""
    status: dict[str, Any] = call("GET", f"/corpora/{corpus}/status")
    return status if (status["run_id"], status["map_state"]) == (run["run_id"], "served") else None


def read(corpus: str, path: str, method: str = "GET", **kwargs: Any) -> Any:
    """A navigation read as a `reader`; whether its answer is within the bounds of an answer is kept in `WITHIN`."""
    answer = httpx.request(method, f"{API}/corpora/{corpus}{path}", headers=READER, timeout=60, **kwargs)
    assert answer.is_success, (path, answer.status_code, answer.text)
    body = answer.json()
    WITHIN.append(len(body.get("nodes", [])) <= NODES and len(body.get("edges", [])) <= EDGES)
    return body


def largest(nodes: list[dict[str, Any]]) -> str:
    return str(max(nodes, key=lambda n: n["size"])["node_ref"])


def branches(corpus: str, concept: dict[str, Any]) -> Any:
    """(chunk, entity, concept) for each concept in another level-1 community than `concept` that an entity of one of
    its representative chunks reaches: the entity's chunks (`MENTIONS`), then the concepts they activate."""
    for medoid in concept["passport"]["medoid_chunks"]:
        chunk = read(corpus, f"/chunks/{medoid['chunk_id']}")
        for entity in chunk["entities"]:
            chunks = read(
                corpus, f"/nodes/{entity['node_ref']}/neighbors", params={"relation": "MENTIONS", "limit": 20}
            )
            seeds = [n["node_ref"] for n in chunks["nodes"]]
            around = read(corpus, "/subgraph", params={"seeds": seeds, "relations": "ACTIVATES"}) if seeds else {}
            for node in around.get("nodes", []):
                ref = node["node_ref"]
                if ref.startswith("concept:") and read(corpus, f"/nodes/{ref}")["parent"] not in (
                    None,
                    concept["parent"],
                ):
                    yield chunk["chunk_id"], entity["node_ref"], ref


def walk(corpus: str) -> bool:
    """07 §10's end-to-end row through the API: open the map, zoom to a concept, open a chunk, follow an entity to
    another branch, run a search; and a hub's two hops. Whether a step failed or an answer passed its bounds."""
    path = [largest(read(corpus, "/map")["nodes"])]
    while not path[-1].startswith("concept:"):
        path.append(largest(read(corpus, "/map", params={"parent": path[-1]})["nodes"]))
    concept = read(corpus, f"/nodes/{path[-1]}")
    print(f"\n{corpus}: the map down to its largest concept: {' > '.join(path)}")
    other = next(branches(corpus, concept), None)
    print(f"a chunk, an entity of it and a concept of the entity in another level-1 community: {other}")
    word = concept["passport"]["top_terms"][0]["term"]
    for mode in ("lexical", "hybrid"):
        found = read(corpus, "/search", method="POST", json={"query": word, "mode": mode})
        print(f"search ({mode}) for the concept's first term: {len(found['results'])} results, {found['mode_used']}")
    hub = read(corpus, "/subgraph", params={"seeds": path[-1], "hops": 2})
    print(f"two hops from that concept: {len(hub['nodes'])} nodes, {len(hub['edges'])} edges, cut {hub['truncated']}")
    print(f"answers within {NODES} nodes and {EDGES} edges: {sum(WITHIN)} of {len(WITHIN)}")
    return other is None or not all(WITHIN)


def measure(corpus: str, run: str) -> None:
    """The map's response time by level, the layout's build time, one and two hops' expansion in SQL."""
    level2 = largest(read(corpus, "/map")["nodes"])
    level1 = largest(read(corpus, "/map", params={"parent": level2})["nodes"])
    print("\n| `GET /map` | median ms | 95th percentile ms |\n|---|---:|---:|")
    for name, params in (("the top level", {}), ("a level-2 community's children", {"parent": level2})) + (
        ("a level-1 community's concepts", {"parent": level1}),
    ):
        spent = []
        for _ in range(20):
            started = time.perf_counter()
            read(corpus, "/map", params=params)
            spent.append(1000 * (time.perf_counter() - started))
        print(f"| {name} | {statistics.median(spent):.0f} | {p95(spent):.0f} |")
    jobs = call("GET", "/jobs", params={"corpus_id": corpus, "job_type": "navigation.build_layout"})["items"]
    print("layout builds, seconds: " + ", ".join(f"{took(j):.2f}" for j in jobs if j["status"] == "succeeded"))
    print("\n| expansion in SQL from 100 concepts | median ms | 95th percentile ms |\n|---|---:|---:|")
    for walked, times in inside(EXPANSION, corpus, run).items():
        print(f"| {walked} | {statistics.median(times):.1f} | {p95(times):.1f} |")


def p95(values: list[float]) -> float:
    return sorted(values)[round(0.95 * (len(values) - 1))]


def part(work: Path, number: int, titles: list[str]) -> dict[str, Any] | None:
    """One part of the live upload, analytics held until its last epoch; its run, or None if a wait ran out. The Qwen3
    server embeds the part, is stopped while the extractor holds the GPU, and answers again afterwards."""
    subprocess.run([*LIVE, "stop", "entity", "analytics"], check=True)
    upload(work, f"part{number}.txt", titles)
    sealed = max(event["batch_seq"] for event in epochs(LIVE_CORPUS, SEALED))
    found = tool(work, "texts", LIVE_CORPUS, "texts.jsonl")
    SERVERS[-1].terminate()  # one model on the GPU at a time
    SERVERS[-1].wait(60)
    extracted = tool(work, "extract", "texts.jsonl", "cache.jsonl")
    print(f"\npart {number}: {len(titles)} titles, batches through {sealed}; {found['texts']} texts to extract,")
    print(f"{extracted['extracted']} extracted ({extracted['failed']} failed)", flush=True)
    SERVERS.append(serve(work))  # for the next part's upload and for search's questions
    stored = tool(work, "import", "texts.jsonl", "cache.jsonl")
    print(f"{stored['rows_found']} rows found, {stored['stored']} stored")
    subprocess.run([*LIVE, "start", "entity"], check=True)
    if (epoch := waited(reached, sealed)) is None:
        print(f"no epoch reached batch {sealed}")
        return None
    # The queued run is raised to the newest epoch. A job claimed before the raise runs on that epoch too, and the
    # one the missed raise enqueues then returns that run (IM-06): the part is one run either way.
    subprocess.run([*LIVE, "start", "analytics"], check=True)
    run: dict[str, Any] | None = waited(newest_run, LIVE_CORPUS, epoch["epoch"])
    if run is None or not waited(passported, run, LIVE_CORPUS) or (status := waited(mapped, run)) is None:
        print(f"no run, passports or served map on epoch {epoch['epoch']}")
        return None
    newest = {payload["scope"]: payload for payload in epochs(LIVE_CORPUS, PASSPORTS)}["communities"]
    print(f"epoch {epoch['epoch']}: " + ", ".join(f"{k} {epoch['counts'][k]}" for k in COUNTS))
    print(f"run {run['run_id']}: communities by level {run['communities_by_level']}, lineage {run['lineage']}")
    print(f"summaries staled: {newest['summaries_staled']}; the map: {status['map_state']}, run {status['run_id']}")
    return run


def own(mode: str) -> str:
    """The Compose project's name, which must be another than the working stack's, as must the proxy's port."""
    project, port = os.environ.get("COMPOSE_PROJECT_NAME", ""), int(os.environ.get("IG_PROXY_PORT", "8080"))
    if project in ("", "insightgraph") or urllib.parse.urlsplit(API).port != port:
        sys.exit(f"{mode} runs in a Compose project of its own: set COMPOSE_PROJECT_NAME, its ports and IG_API_URL")
    return project


def live(titles: list[Path]) -> int:
    """The live upload in two parts; exit 1 if a part's run is not served, a community the second run merged or split
    does not resolve to its successors, or the walk fails."""
    project = own("--live")
    if healthy():
        sys.exit("a server already answers on the Qwen3 server's port: stop it first")
    work = Path(os.environ.get("IG_LIVE_WORK") or tempfile.mkdtemp(prefix="ig-live-")).resolve()
    work.mkdir(parents=True, exist_ok=True)
    print(f"working files, which hold corpus text: {work}")
    lines = [line.strip() for path in titles for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    runs = []
    try:
        SERVERS.append(serve(work))  # before the gateway, which probes its embedding routes at its start
        subprocess.run([*LIVE, "up", "--wait", "--build"], check=True)
        chat = any(label.get("route") == "summary" for _, label, _ in metrics())
        if chat and not LEDGER:
            sys.exit("the provider's summary route needs IG_REQUEST_LEDGER")
        instead = {
            "embedding": profile(ROOT / "services/ingestion/src/ig_ingestion/live.json", "embedding", "qwen3"),
            "growth": profile(ROOT / "services/graph/src/ig_graph/live.json", "growth", "qwen3"),
        }
        instead |= {"summary": profile(DESCRIPTION, "summary", "default")} if chat else {}
        bind(LIVE_CORPUS, "the live upload", SERVICES, instead)
        for number, titled in enumerate((lines[: len(lines) // 2], lines[len(lines) // 2 :]), start=1):
            with ledgered(f"live part {number}") if chat else contextlib.nullcontext() as check:
                if (run := part(work, number, titled)) is None or (check and not rewarmed(check, number)):
                    sys.exit(f"live part {number}: no run, served map or pre-warm")  # stops description first
            runs.append(run)
    finally:
        if len(runs) < 2:
            for server in SERVERS:
                server.terminate()
            print(f"the live upload stopped: remove project {project} (`down -v`) before another run")
    print(f"\nthe served run switched from {runs[0]['run_id']} to {runs[1]['run_id']}")
    ended = [(e, f, t) for e, fs, t in inside(SUCCESSORS, runs[1]["run_id"]) for f in fs]
    resolved = [read(LIVE_CORPUS, f"/nodes/community:{f}") for _, f, _ in ended]
    named = [
        (node["status"], sorted(node["redirect"] or []))
        == ({"merge": "merged", "split": "split"}[e], sorted(f"community:{i}" for i in t))
        for (e, _, t), node in zip(ended, resolved, strict=True)
    ]
    print(f"communities the second run merged or split, resolved to their successors: {sum(named)} of {len(named)}")
    differs = walk(LIVE_CORPUS) or not all(named) or (chat and not current(LIVE_CORPUS))
    print(f"the Qwen3 server (process {SERVERS[-1].pid}) keeps answering search's questions; stop it when done")
    return int(differs)


def metrics() -> list[tuple[str, dict[str, str], float]]:
    """The gateway's counters and gauges, read inside its container: they live in its memory, from its start."""
    command = [*COMPOSE, "exec", "-T", GATEWAY, "python", "-c", METRICS]
    lines = subprocess.run(command, capture_output=True, text=True, check=True, timeout=60).stdout.splitlines()
    found = (re.fullmatch(r"(\w+)\{(.*)\} (\S+)", line) for line in lines)
    return [(m[1], dict(re.findall(r'(\w+)="([^"]*)"', m[2])), float(m[3])) for m in found if m]


def requests() -> int:
    """The chat requests the gateway took since its start, those in flight included: each a call of the provider, or a
    refusal of its own."""
    named = ("ig_gateway_requests_total", "ig_gateway_in_flight")
    return round(sum(v for name, label, v in metrics() if name in named and label["route"] in CHAT))


def ledger(path: str = LEDGER) -> int:
    """The model requests the ledger at `path` holds, of every run of the milestone. An empty ledger gets its header
    first; one whose first line is another ends the run, before any request."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write("\t".join(HEADER) + "\n")
    with open(path, encoding="utf-8", newline="") as handle:
        rows = csv.reader(handle, delimiter="\t")
        if tuple(next(rows, ())) != HEADER:
            sys.exit(f"{path}: the ledger's first line is not its header {' '.join(HEADER)}")
        return sum(int(row[2]) for row in rows)


def over(spent: int, coming: int) -> bool:
    """Whether `coming` more model requests, `spent` made already, pass the budget (PL-93): the request that reaches
    it is made, the next is not."""
    return spent + coming > BUDGET


@contextlib.contextmanager
def ledgered(phase: str) -> Iterator[Callable[..., None]]:
    """A phase of model requests. It yields a check, called before each request the phase makes, with the count of those
    it is about to make at once, and while the pre-warm runs: it ends the run if the ledger's total, the requests the
    gateway took since the phase began and those to come would pass the budget. The phase's requests are added to the
    ledger, also when it fails: then the description process, the chat routes' only caller, is stopped first, so that no
    generation starts after the count."""
    spent, before = ledger(), requests()

    def check(coming: int = 1) -> None:
        if over(spent + requests() - before, coming):
            sys.exit(f"{phase}: the budget of {BUDGET} model requests is spent")

    check()
    try:
        yield check
    except BaseException:
        subprocess.run([*COMPOSE, "stop", "description"], check=False)
        raise
    finally:
        try:
            made = requests() - before
        except subprocess.SubprocessError:
            made = -1
        lost = "" if made >= 0 else ", the gateway's count was lost: correct the row by hand"  # a restart resets it
        with open(LEDGER, "a", encoding="utf-8", newline="") as handle:
            handle.write(
                f"{datetime.now():%Y-%m-%d}\t{phase}\t{max(made, 0)}\t{os.environ['COMPOSE_PROJECT_NAME']}{lost}\n"
            )
        print(f"{phase}: {made} model requests{lost}; the ledger holds {ledger()} of {BUDGET}", flush=True)


def prewarmed(check: Callable[[], None], corpus: str = CORPUS, count: int = 1) -> list[dict[str, Any]] | None:
    """The corpus's succeeded pre-warm jobs, once there are `count`; meanwhile `check` ends the run at the budget."""
    check()
    jobs = call("GET", "/jobs", params={"corpus_id": corpus, "job_type": PREWARM, "status": "succeeded"})["items"]
    return jobs if len(jobs) >= count else None


def rewarmed(check: Callable[[], None], number: int) -> bool:
    """Whether the live upload's `number`th pre-warm succeeded: its time, and the states of the corpus's summaries
    and of the top level's circles on the map."""
    if (jobs := waited(prewarmed, check, LIVE_CORPUS, number)) is None:
        print(f"no pre-warm after part {number}")
        return False
    newest = max(jobs, key=lambda job: job["finished_at"])
    states = list(inside(SUMMARISED, LIVE_CORPUS).values())
    counts = ", ".join(f"{state} {states.count(state)}" for state in sorted(set(states)))
    print(f"pre-warm: {took(newest):.1f} s; summaries by state: {counts}; {shown_titles(LIVE_CORPUS)}", flush=True)
    return True


def shown_titles(corpus: str) -> str:
    """How many of the served map's top-level circles show a summary's title."""
    nodes = read(corpus, "/map")["nodes"]
    return f"the map's top level: {len(nodes)} circles, {sum(n['title'] is not None for n in nodes)} with a title"


def current(corpus: str) -> bool:
    """06 §10 criterion 3 through the API as a reader: whether no node with a summary row that is no longer `active`
    shows a `fresh` summary in its details or answers a summary."""
    held = []
    for node in inside(SUMMARISED, corpus):
        if (details := read(corpus, f"/nodes/{node}"))["status"] != "active":
            asked = httpx.post(f"{API}/corpora/{corpus}/nodes/{node}/summary", headers=READER, json={}, timeout=60)
            held.append((details["summary"] or {}).get("state") != "fresh" and asked.status_code == 404)
    print(f"nodes with a summary row that are no longer active: {len(held)}, none served as current: {all(held)}")
    return all(held)


def rebound(summary: dict[str, Any]) -> None:
    """The corpus bound to the `summary` profile, every other binding kept."""
    corpus = call("GET", f"/corpora/{CORPUS}")
    profiles = corpus["profiles"] | {"summary": call("POST", "/profiles", json=summary)["profile_id"]}
    call("PUT", f"/corpora/{CORPUS}", json={"title": corpus["title"], "profiles": profiles})


def streamed(node: str) -> dict[str, Any]:
    """A node's summary streamed through the proxy as a reader: seconds to its first `delta` and to its end, and the
    event that ended it."""
    started, first, end = time.perf_counter(), None, None
    url, accept = f"{API}/corpora/{CORPUS}/nodes/{node}/summary", READER | {"Accept": "text/event-stream"}
    with httpx.stream("POST", url, headers=accept, json={}, timeout=300) as answer:
        for line in answer.iter_lines():
            if line == "event: delta" and first is None:
                first = time.perf_counter() - started
            elif line in ("event: done", "event: error"):
                end = line.removeprefix("event: ")
    return {"node": node, "first": first, "whole": time.perf_counter() - started, "end": end or answer.status_code}


def one_by_one(nodes: list[str], check: Callable[[], None]) -> list[dict[str, Any]]:
    """The nodes' summaries streamed one after another, the budget checked before each."""
    asked = []
    for node in nodes:
        check()
        asked.append(streamed(node))
    return asked


def first_texts() -> tuple[float, float]:
    """The gateway's seconds from a streamed `summary` request to the provider's first text, summed, and the count of
    those requests."""
    counted = {name: v for name, label, v in metrics() if label.get("route") == "summary"}
    return counted.get("ig_gateway_first_token_seconds_total", 0.0), counted.get("ig_gateway_first_tokens_total", 0.0)


def timed(name: str, asked: list[dict[str, Any]]) -> None:
    firsts = [a["first"] for a in asked if a["first"] is not None]
    wholes = [a["whole"] for a in asked]
    ended = ", ".join(f"{end} {sum(a['end'] == end for a in asked)}" for end in sorted({str(a["end"]) for a in asked}))
    shown = f"{statistics.median(firsts):.2f} | {max(firsts):.2f}" if firsts else "- | -"
    print(f"| {name} | {len(asked)} | {shown} | {statistics.median(wholes):.2f} | {max(wholes):.2f} | {ended} |")


def used(rows: list[dict[str, Any]]) -> str:
    """The stored summaries' provider token counts, per summary, and their bodies' lengths and links."""
    usage = [row["usage"] for row in rows if row["usage"]]
    if not usage:
        return "no usage"
    mean = {k: statistics.mean(u[k] for u in usage) for k in ("prompt_tokens", "completion_tokens", "requests")}
    largest = max((u["prompt_tokens"] for u in usage if u["requests"] == 1), default=0)  # a repair's usage is a sum
    bodies = [len(row["text"]) for row in rows if row["usage"]]
    links = [len(row["links"]) for row in rows if row["usage"]]
    return (
        f"{len(usage)} summaries, per summary {mean['prompt_tokens']:.0f} input and {mean['completion_tokens']:.0f}"
        f" output tokens in {mean['requests']:.2f} requests; largest input of a summary made in one request"
        f" {largest}; bodies {min(bodies)} to {max(bodies)} characters (median {statistics.median(bodies):.0f}),"
        f" links {min(links)} to {max(links)}"
    )


def written() -> dict[str, dict[str, Any]]:
    """Every node with a passport and its summary's row, read inside description's container, largest first."""
    return {row["node"]: row for row in inside(WRITTEN, CORPUS, service="description")}


def warmed(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The reference corpus loaded with `summary` bound and the analytics process held until its last epoch, so that
    the load is one run and one pre-warm (decision 26); the rows the pre-warm stored `fresh`."""
    with ledgered("model pre-warm") as check:
        subprocess.run([*COMPOSE, "stop", "analytics"], check=True)
        bind(CORPUS, "the reference corpus with summaries", SERVICES, {"summary": summary})
        loaded(CORPUS)
        sealed = max(event["batch_seq"] for event in epochs(CORPUS, SEALED))
        if (epoch := waited(reached, sealed, CORPUS)) is None:
            sys.exit(f"no epoch reached batch {sealed}")
        subprocess.run([*COMPOSE, "start", "analytics"], check=True)
        if (run := waited(newest_run, CORPUS, epoch["epoch"])) is None or not waited(passported, run):
            sys.exit("no run on the last epoch, or no passports of it")
        [job] = waited(prewarmed, check) or sys.exit("no pre-warm")
    rows = written()
    [event] = [payload for payload in epochs(CORPUS, GENERATED) if payload["origin"] == "prewarm"]
    warm = {node: row for node, row in rows.items() if row["origin"] == "prewarm" and row["state"] == "fresh"}
    states = [str(row["state"]) for row in rows.values()]
    print(f"\nrun {run['run_id']} on epoch {run['based_on_epoch']}: communities by level {run['communities_by_level']}")
    print(f"pre-warm: {took(job):.1f} s, {event['count']} summaries stored; {used(list(warm.values()))}")
    counts = ", ".join(f"{state} {states.count(state)}" for state in sorted(set(states)))
    print(f"summary states of the nodes with a passport: {counts}")
    if waited(mapped, run, CORPUS) is None:
        sys.exit("no served map of the run")
    print(shown_titles(CORPUS))
    return warm


def routes() -> None:
    """The gateway's counters by chat route and outcome."""
    counted = metrics()
    print("\n| gateway route | outcome | requests | mean s | first text, mean s | tokens |")
    print("|---|---|---:|---:|---:|---:|")
    for route in CHAT:
        mine = {(name, label.get("outcome")): v for name, label, v in counted if label.get("route") == route}
        first = mine.get(("ig_gateway_first_token_seconds_total", None), 0.0)
        first /= max(mine.get(("ig_gateway_first_tokens_total", None), 0.0), 1.0)
        tokens = mine.get(("ig_gateway_tokens_total", None), 0.0)
        for (name, outcome), count in sorted(mine.items(), key=str):
            if name == "ig_gateway_requests_total":
                spent = mine[("ig_gateway_request_seconds_total", outcome)] / count
                print(f"| {route} | {outcome} | {count:.0f} | {spent:.2f} | {first:.2f} | {tokens:.0f} |")


def model() -> int:
    """The reference corpus's summaries by the chat provider (plan WP8.8, decisions 23 and 26): the pre-warm, summaries
    on demand one at a time and eight at once, and both `thinking` settings on a sample; exit 1 if a stream did not end
    with `done`. The gateway is stopped at the end, so that no model answers behind the map."""
    project = own("--model")
    if not (JOURNAL and LEDGER):
        sys.exit("--model needs IG_REFERENCE_JOURNAL, whose texts the summaries read, and IG_REQUEST_LEDGER")
    if not any(label.get("route") == "summary_adaptive" for _, label, _ in metrics()):
        sys.exit("--model needs the gateway on the routes file gateway.chat.json (IG_DEMO_ROUTES)")
    print(f"project {project}: summaries by the chat provider; the ledger holds {ledger()} of {BUDGET}", flush=True)
    summary = profile(DESCRIPTION, "summary", "default")
    config = summary["config"]  # the adaptive setting under a larger cap, which thinking shares (decision 23)
    larger = config | {"route": "summary_adaptive", "output": config["output"] | {"max_tokens": 2000}}
    try:
        warm = warmed(summary)
        unasked = [node for node, row in written().items() if row["state"] is None and row["level"] == 0][:13]
        with ledgered("model on demand") as check:
            opened = first_texts()
            alone = one_by_one(unasked[:5], check)
            closed = first_texts()
            check(len(unasked[5:]))  # the eight start together: counted before they start
            with ThreadPoolExecutor(8) as pool:
                together = list(pool.map(streamed, unasked[5:]))
        sample = sorted(warm)[:5]
        with ledgered("model thinking sample") as check:
            rebound(summary | {"name": "adaptive", "config": larger})
            thought = one_by_one(sample, check)
            between = written()
            rebound(summary)
            again = one_by_one(sample, check)
        after = written()
        print("\n| streamed through the proxy | count | first text, median s | max | whole, median s | max | ended |")
        print("|---|---:|---:|---:|---:|---:|---|")
        timed("on demand, one at a time", alone)
        timed("on demand, eight at once", together)
        timed("thinking adaptive, one at a time", thought)
        timed("thinking disabled again, one at a time", again)
        gateway = (closed[0] - opened[0]) / max(closed[1] - opened[1], 1.0)
        reader = statistics.mean(a["first"] for a in alone if a["first"] is not None)
        print(f"\none at a time, the same requests: the first text after {reader:.2f} s for the reader, on average,")
        print(f"and after {gateway:.2f} s from the gateway's receipt of the request to the provider's first text")
        print(f"on demand: {used([after[a['node']] for a in alone + together])}")
        print(f"thinking adaptive: {used([between[node] for node in sample])}")
        print(f"thinking disabled again: {used([after[node] for node in sample])}")
        routes()
        if SUMMARIES:
            pairs = {n: {"pre-warmed": warm[n], "adaptive": between[n], "disabled": after[n]} for n in sample}
            with open(SUMMARIES, "w", encoding="utf-8") as handle:
                json.dump({"summaries": list(after.values()), "thinking": pairs}, handle, ensure_ascii=False, indent=1)
        ended = any(asked["end"] != "done" for asked in alone + together + thought + again)
        return int(ended or not current(CORPUS))
    finally:
        subprocess.run([*COMPOSE, "stop", GATEWAY], check=True)


def main() -> int:
    if sys.argv[1:2] == ["--live"]:
        return live([Path(name) for name in sys.argv[2:]])
    if sys.argv[1:2] == ["--model"]:
        return model()
    bind(CORPUS, "the reference corpus, both layers, communities and passports", SERVICES)
    subprocess.run([*COMPOSE, "stop", GATEWAY], check=True)
    try:
        loaded(CORPUS)
        differs, run = communities()
        return int(run is None or passports(run) | differs | served(run))
    finally:
        subprocess.run([*COMPOSE, "start", GATEWAY], check=True)


if __name__ == "__main__":
    sys.exit(main())
