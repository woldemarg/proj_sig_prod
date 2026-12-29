"""The graph process (04 §9; plan decision 11): `python -m ig_graph` registers the service's profile set, serves
`/health`, `/ready` and `/metrics` on its main thread and runs the `graph-latent`, `graph-epochs` and `graph-structural`
workers on three others, configured by `IG_*` variables (11 §4)."""

import json
import os
import socket
import subprocess
import sys
import threading

import entitytest
import httpx
import ig_graph.__main__ as graph
import pytest
from fastapi.testclient import TestClient
from graphtest import ABSOLUTE, ROWS, run, schedule, sealed, write
from ig_common import settings
from ig_common.worker import Task
from ig_graph import latent, structural
from ig_graph.__main__ import Settings, create
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import GROW, bind, enqueue, job, until

UNREACHABLE = "postgresql://graph:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port: refused, or a timeout


def test_the_process_refuses_to_start_without_its_database() -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("IG_")}
    result = subprocess.run([sys.executable, "-m", "ig_graph"], env=env, capture_output=True, timeout=60)
    assert result.returncode == 1
    assert "IG_DATABASE_URL is missing" in result.stderr.decode()


def test_the_process_listens_on_loopback_unless_its_container_says_otherwise() -> None:
    config = settings.load(Settings, {"IG_DATABASE_URL": "postgresql://unused"})
    assert config.graph_http_host == "127.0.0.1"  # plan decision 12: no open port before the proxy


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("IG_GRAPH_POLL_SECONDS", "-1"),  # it would spin the worker
        ("IG_GRAPH_POLL_SECONDS", "inf"),  # a wait too long for `Event.wait`
        ("IG_GRAPH_HTTP_PORT", "65536"),
    ],
)
def test_the_process_refuses_a_value_outside_its_bounds(name: str, value: str) -> None:
    with pytest.raises(settings.SettingsError, match=f"{name} is invalid"):
        settings.load(Settings, {"IG_DATABASE_URL": "postgresql://unused", name: value})


def test_the_app_is_not_ready_while_its_database_is_out_of_reach() -> None:
    with TestClient(create(UNREACHABLE)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503


def test_the_process_ends_with_a_log_line_when_its_worker_cannot_reach_the_database() -> None:
    env = os.environ | {"IG_DATABASE_URL": UNREACHABLE, "IG_GRAPH_HTTP_PORT": "0"}
    result = subprocess.run([sys.executable, "-m", "ig_graph"], env=env, capture_output=True, timeout=60)
    assert result.returncode == 1  # its restart policy starts it again, as the ingestion process
    lines = [json.loads(line) for line in result.stdout.decode().splitlines()]
    assert all(line["service.name"] == "graph" for line in lines)
    assert any(line["message"] == "the worker stopped" for line in lines)


@needs_database
def test_the_process_releases_its_running_job_when_its_server_stops(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    # 11 §9: on SIGTERM the server returns; the worker claims nothing more and its job goes back to the queue unspent
    started, finish = threading.Event(), threading.Event()

    def handler(task: Task) -> None:
        started.set()
        finish.wait(10)

    with connect(url, "coordinator") as conn:
        enqueue(conn, job(1))
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "graph"))
    monkeypatch.setenv("IG_GRAPH_POLL_SECONDS", "0.05")
    monkeypatch.setattr(graph, "HANDLERS", {GROW: handler})
    monkeypatch.setattr(graph.logs, "configure", lambda service: None)
    monkeypatch.setattr(graph.uvicorn, "run", lambda *args, **kwargs: started.wait(10))
    graph.main()
    finish.set()  # the handler returns unfinished: its failure is refused as well
    for thread in threading.enumerate():
        if thread.name == "worker":
            thread.join(10)
    assert rows(url, "SELECT status, attempt, lease_owner FROM pipeline.jobs") == [("queued", 0, None)]


@needs_database
def test_the_process_builds_the_structural_layer_while_its_latent_worker_holds_a_growth(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, finish = threading.Event(), threading.Event()
    built = "SELECT status FROM pipeline.jobs WHERE job_type = %s"

    def grow(task: Task) -> None:
        started.set()
        finish.wait(10)

    def serve(app: object, **options: object) -> None:  # 04 §9: a build never waits behind a growth
        assert started.wait(10)
        config = ABSOLUTE
        entitytest.bound(url, structural=config)
        entitytest.document(url, "a", ["Ada Ito met Bo Lund."])
        entitytest.sealed(url)
        entitytest.settle(url, build=False)  # resolved here; the process's own worker builds it
        assert until(lambda: rows(url, built, structural.JOB) == [("succeeded",)], 30)
        finish.set()

    with connect(url, "coordinator") as conn:
        enqueue(conn, job(1))
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "graph"))
    monkeypatch.setenv("IG_GRAPH_POLL_SECONDS", "0.05")
    monkeypatch.setitem(graph.HANDLERS, GROW, grow)
    monkeypatch.setattr(graph.logs, "configure", lambda service: None)
    monkeypatch.setattr(graph.uvicorn, "run", serve)
    released: list[bool] = []
    release = graph.Worker.release
    monkeypatch.setattr(graph.Worker, "release", lambda self: released.append(release(self)) or released[-1])
    graph.main()
    assert len(released) == 3  # every worker's job goes back once the server returns
    registered = "SELECT kind, name FROM pipeline_api.profiles_v1 WHERE kind IN ('growth', 'structural') ORDER BY 1, 2"
    assert {("growth", "parity"), ("structural", "absolute")} <= set(rows(url, registered))  # the process's set


@needs_database
def test_the_process_publishes_a_grown_batch_while_a_growth_runs_and_others_wait(
    url: str, growth: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    started, finish = threading.Event(), threading.Event()

    def grow(task: Task) -> None:
        if task.job["input"]["batch_seq"] == 1:
            return latent.grow(task)
        started.set()
        finish.wait(30)

    def serve(app: object, **options: object) -> None:
        assert started.wait(30)  # batch 2 grows, batch 3 waits: both queued before batch 1's epoch
        schedule(url)
        assert until(lambda: rows(url, "SELECT through_batch_seq FROM graph.epochs") == [(1,)], 10)
        growths = "SELECT status FROM pipeline.jobs WHERE job_type = %s ORDER BY sequence"
        assert rows(url, growths, GROW) == [("succeeded",), ("running",), ("queued",)]

    for seq, x in enumerate(ROWS[:3], start=1):
        write(url, (f"d{seq}", x))
        sealed(url)
    monkeypatch.setenv("IG_DATABASE_URL", role_url(url, "graph"))
    monkeypatch.setenv("IG_GRAPH_POLL_SECONDS", "0.05")
    monkeypatch.setitem(graph.HANDLERS, GROW, grow)
    monkeypatch.setattr(graph.logs, "configure", lambda service: None)
    monkeypatch.setattr(graph.uvicorn, "run", serve)
    try:
        graph.main()
    finally:
        finish.set()  # the handler returns unfinished: its job went back to the queue
        for thread in threading.enumerate():
            if thread.name == "worker":
                thread.join(10)


@needs_database
def test_the_metrics_are_the_statistics_of_each_corpus_latest_batch(url: str, growth: str) -> None:
    for seq, x in enumerate(ROWS[:2], start=1):
        write(url, (f"d{seq}", x))
        sealed(url)
        assert run(url)
    [(stats, growth_run)] = rows(url, "SELECT statistics, growth_run FROM graph.growth_log WHERE batch_seq = 2")
    with connect(url) as admin:  # a later consolidation, a run being built, and another corpus's batch
        log = "INSERT INTO graph.growth_log (idempotency_key, growth_run, batch_seq, statistics, result) VALUES"
        admin.execute(log + " ('consolidated', %s, NULL, '{}', '{}')", (growth_run,))
        runs = "INSERT INTO graph.growth_runs (corpus_id, growth_profile, embedding_profile, state) VALUES"
        for corpus, state in (("c", "building"), ("d", "active")):
            [(other,)] = admin.execute(runs + " (%s, %s, 'e', %s) RETURNING growth_run", (corpus, growth, state))
            admin.execute(log + " (%s, %s, 9, '{\"rows\": 99, \"counts\": {}}', '{}')", (state, other))
    with TestClient(create(role_url(url, "graph"))) as client:
        text = client.get("/metrics").text
    for name in ("rows", "kept", "concepts", "memberships"):
        value = stats.get(name, stats["counts"].get(name))
        assert f'ig_graph_batch_{name}{{corpus_id="c"}} {value}\n' in text, name
    assert 'ig_graph_batch_rows{corpus_id="d"} 99\n' in text
    assert "numeric" not in text and text.count("# TYPE ig_graph_batch_rows gauge") == 1


def get(port: int, path: str) -> httpx.Response | None:
    try:
        return httpx.get(f"http://127.0.0.1:{port}{path}", timeout=2)
    except httpx.TransportError:
        return None


@needs_database
def test_the_process_registers_its_profiles_grows_and_publishes_a_sealed_batch_and_reports_its_statistics(
    url: str,
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = os.environ | {
        "IG_DATABASE_URL": role_url(url, "graph"),
        "IG_GRAPH_HTTP_PORT": str(port),
        "IG_GRAPH_POLL_SECONDS": "0.05",
    }
    command = [sys.executable, "-m", "ig_graph"]
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        try:
            assert until(lambda: (response := get(port, "/ready")) is not None and response.status_code == 200, 30)
            registered = "SELECT profile_id FROM pipeline_api.profiles_v1 WHERE kind = 'growth' AND name = 'parity'"
            assert until(lambda: len(rows(url, registered)) == 1, 30)  # the worker registers it before its first job
            [(growth,)] = rows(url, registered)
            bind(url, name="p", growth=growth, embedding={})  # the corpus binds the profile the process registered
            write(url, ("a", ROWS[0]))
            sealed(url)

            def published() -> bool:
                schedule(url)  # the scheduler's pass after the growth queues the epoch
                return rows(url, "SELECT epoch FROM graph.epochs") == [(1,)]

            assert until(published, 120)
            metrics = get(port, "/metrics")
            assert metrics is not None and f'ig_graph_batch_rows{{corpus_id="c"}} {len(ROWS[0])}' in metrics.text
            assert (health := get(port, "/health")) is not None and health.status_code == 200
        finally:
            process.kill()
        output = process.communicate(timeout=10)[0].decode().splitlines()
    assert output and all(json.loads(line)["service.name"] == "graph" for line in output)  # JSON lines (11 §7)
