"""`ig_common.tracing` against a server that records what it is sent (`tracetest`). MLflow keeps its settings for a
whole process, so what is asked of its start and its end runs in processes of its own."""

import contextvars
import os
import subprocess
import sys
import textwrap
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from ig_common import gateway, tracing
from ig_common.http import ApiError
from tracetest import Server, serving, traced

ANSWER = {
    "model": "org/m",
    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop", "message": {"role": "assistant", "content": "A."}}],
    "usage": {"prompt_tokens": 90, "completion_tokens": 10, "total_tokens": 100, "cached_prompt_tokens": 80},
}

SIGNS = ("PYTEST_CURRENT_TEST", "GITHUB_ACTIONS", "CI")


class Stopped(Exception):
    """What a service raises when its caller cancels."""


@pytest.fixture(scope="module")
def started() -> Iterator[Server]:
    with traced(Stopped) as server:
        yield server


@pytest.fixture
def server(started: Server) -> Server:
    assert tracing.drained(5)
    started.clear()
    return started


def test_a_trace_holds_its_steps_its_tags_and_its_model_calls(server: Server) -> None:
    replay = {"content": [{"signature": "opaque"}]}
    turn = {"role": "assistant", "content": "I look.", "reasoning": "Where?", "replay": replay}
    request = {"model": "agent", "messages": [{"role": "user", "content": "Що сталося?"}, turn], "tools": [{"x": 1}]}
    with tracing.root("turn", {"question": "Що сталося?"}, session="s1", corpus_id="c", level=None, epoch=3) as trace:
        with tracing.span("model", "CHAIN", {"messages": 2}) as step:
            with tracing.chat(request) as call:
                call.answered(ANSWER | {"choices": [ANSWER["choices"][0] | {"message": turn}]})
            step.gave({"decided": "answer"})
        tracing.tag(state="answered")
        trace.gave("A.")
    assert request["messages"][1]["replay"] is replay  # the gateway's request is as it was
    assert tracing.drained(5)
    [(key, summary)] = server.traces.items()
    assert server.tree(key) == [(0, "turn"), (1, "model"), (2, "chat")]
    assert server.tags(key) == {"corpus_id": "c", "epoch": "3", "state": "answered", "model": "org/m"}
    assert summary["trace_metadata"]["mlflow.trace.session"] == "s1"
    root, model, chat = sorted(server.spans[key], key=lambda span: span.start)
    assert (root.given, root.gave) == ({"question": "Що сталося?"}, "A.")
    assert (model.given, model.gave) == ({"messages": 2}, {"decided": "answer"})
    shown = {"role": "assistant", "content": "I look.", "reasoning": "Where?"}
    assert chat.given == request | {"messages": [request["messages"][0], shown]}
    assert chat.gave == {"choices": [{"message": shown, "finish_reason": "stop"}]}
    assert chat.attributes["mlflow.chat.tools"] == [{"x": 1}]
    assert chat.attributes["mlflow.chat.tokenUsage"] == {
        "input_tokens": 90,
        "output_tokens": 10,
        "total_tokens": 100,
        "cache_read_input_tokens": 80,
    }


def test_a_call_that_was_sent_again_says_what_each_attempt_failed_by(
    server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(code: str) -> httpx.Response:
        return httpx.Response(503, json={"error": {"code": code, "message": "SECRET", "retryable": True}})

    answers = [refused("dependency_unavailable"), refused("rate_limited"), *[httpx.Response(200, json=ANSWER)] * 3]
    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: answers.pop(0)))
    monkeypatch.setattr(gateway.time, "sleep", lambda _: None)
    with tracing.root("turn", 1):
        for _ in range(2):
            with tracing.chat({"messages": []}) as call:
                call.answered(gateway.request(client, "POST", "/x", {}, deadline=time.monotonic() + 60))
    gateway.request(client, "POST", "/x", {})  # and without a trace nothing is told
    assert tracing.drained(5)
    [spans] = server.spans.values()
    in_order = sorted(spans, key=lambda span: span.start)
    told = [span.attributes.get("retried") for span in in_order if span.name == "chat"]
    assert told == [["dependency_unavailable", "rate_limited"], None] and not any(span.failed for span in spans)


def test_a_root_inside_another_trace_has_no_parent_and_the_other_goes_on(server: Server) -> None:
    with tracing.root("outer", None):
        with tracing.root("inner", None), tracing.span("within", "CHAIN", None):
            pass
        with tracing.span("after", "CHAIN", None):
            pass
    assert tracing.drained(5)
    trees = sorted(server.tree(key) for key in server.traces)
    assert trees == [[(0, "inner"), (1, "within")], [(0, "outer"), (1, "after")]]


def test_a_step_on_a_pool_s_thread_lies_under_the_step_that_gave_it(server: Server) -> None:
    def tool(n: int) -> None:
        with tracing.span(f"tool {n}", "TOOL", n):
            time.sleep(0.05)

    with ThreadPoolExecutor(4) as pool, tracing.root("turn", None), tracing.span("tools", "CHAIN", None):
        made = [pool.submit(contextvars.copy_context().run, tool, n) for n in range(4)]
        for one in made:
            one.result()
    assert tracing.drained(5)
    [key] = server.traces
    assert sorted(server.tree(key)) == [(0, "turn"), (1, "tools"), *((2, f"tool {n}") for n in range(4))]


def test_nothing_is_left_of_a_step_without_an_open_trace(server: Server) -> None:
    with tracing.span("model", "CHAIN", 1) as step, tracing.chat({"messages": []}) as call:
        step.gave(1)
        call.answered(ANSWER)
        tracing.tag(state="answered")
    assert tracing.drained(5) and not server.spans and not server.traces


@pytest.mark.parametrize(
    ("raised", "tags"),
    [
        (ValueError("no"), {"state": "failed", "reason": "internal_error"}),
        (ApiError("rate_limited", "no"), {"state": "failed", "reason": "rate_limited"}),
        (Stopped(), {"state": "cancelled"}),
        (SystemExit(0), {"state": "cancelled"}),
        (GeneratorExit(), {"state": "cancelled"}),
    ],
)
def test_what_ends_a_trace_is_told_apart_and_passed_on_as_it_was(
    server: Server, raised: BaseException, tags: dict[str, str]
) -> None:
    with pytest.raises(type(raised)) as passed, tracing.root("turn", None), tracing.span("model", "CHAIN", None):
        raise raised
    assert passed.value is raised and tracing.drained(5)
    [key] = server.traces
    assert server.tags(key) == tags
    assert [span.failed for span in server.spans[key]] == [tags["state"] == "failed"] * 2
    stopped = None if tags["state"] == "failed" else "cancelled"  # a step that failed has its error
    assert [span.attributes.get("state") for span in server.spans[key]] == [stopped] * 2


def test_no_step_searches_the_disk_for_a_module(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """MLflow asks at every step for modules that its tracing package lacks, and Python remembers no failed import."""

    def traces() -> bool:
        with tracing.root("turn", None), tracing.chat({"messages": []}) as call:
            call.answered(ANSWER)
        return tracing.drained(5)

    assert traces()  # what the first one loads
    searched: list[str] = []

    class Finder:
        @staticmethod
        def find_spec(name: str, *_: object) -> None:
            searched.append(name)

    monkeypatch.setattr(sys, "meta_path", [Finder, *sys.meta_path])
    assert traces() and not searched


def test_a_trace_left_in_another_context_ends_its_work_as_an_untraced_one_does(server: Server) -> None:
    def work() -> Iterator[int]:
        with tracing.root("turn", None):
            yield 1
        yield 2

    made = work()
    assert [contextvars.copy_context().run(next, made) for _ in range(2)] == [1, 2]
    assert tracing.drained(5) and len(server.traces) == 1


def test_what_mlflow_would_lose_a_span_or_a_trace_for_is_written_as_a_text(server: Server) -> None:
    edges = [2**63 - 1, -(2**63)]
    with tracing.root("turn", {"n": 2**70, "edges": edges, "some": {1}, "half": "a\ud800b"}) as trace:
        trace.gave(2**63)
    assert tracing.drained(5)
    [[span]] = server.spans.values()
    assert span.given == {"n": str(2**70), "edges": edges, "some": [1], "half": "a?b"} and span.gave == str(2**63)
    assert len(server.traces) == 1


def test_a_text_that_is_a_file_s_address_stays_in_its_step(server: Server) -> None:
    text = "data:text/plain;base64,SGVsbG8="  # which MLflow would send to the server's files
    with tracing.root("turn", text) as root:
        root.gave({"text": text})
    assert tracing.drained(5)
    [[span]] = server.spans.values()
    assert (span.given, span.gave) == (text, {"text": text}) and not any("artifacts" in path for path in server.paths)


@pytest.mark.parametrize(
    "part",
    [
        "start_span_no_context",
        "entities.LiveSpan.set_outputs",
        "tracing.trace_manager.InMemoryTraceManager.get_instance",
        "entities.LiveSpan.end",
    ],
)
def test_a_failure_within_mlflow_is_a_line_of_its_type_and_the_work_goes_on(
    server: Server, part: str, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("SECRET-TEXT")

    done = []
    with (
        monkeypatch.context() as patched,
        tracing.root("turn", None) as trace,
        tracing.chat({"messages": []}) as call,
    ):
        patched.setattr(f"mlflow.{part}", broken)
        call.answered(ANSWER)
        trace.gave(1)
        tracing.tag(state="answered")
        with tracing.span("late", "CHAIN", None):
            done.append("late")
    assert done == ["late"]
    said = {record.getMessage() for record in caplog.records if record.name == "ig_common.tracing"}
    assert "a trace was not written: RuntimeError" in said and "SECRET" not in "".join(said)


# ---- a process's start and end


def run(code: str, *args: str, seconds: float = 60.0) -> subprocess.CompletedProcess[str]:
    """`code` in a process of its own, after the lines each of them needs, and with no sign of a test: MLflow sends no
    usage data where it sees one, whatever it is told."""
    head = "import sys, time\nfrom ig_common import tracing\nurl = sys.argv[1] if sys.argv[1:] else None\n"
    command = [sys.executable, "-c", head + textwrap.dedent(code), *args]
    env = {name: value for name, value in os.environ.items() if name not in SIGNS} | {"PYTHONUTF8": "1"}
    return subprocess.run(command, capture_output=True, text=True, timeout=seconds, env=env)


@pytest.mark.parametrize(("url", "days"), [(None, 14), ("http://127.0.0.1:1", 0)])
def test_off_nothing_of_mlflow_is_loaded_and_every_step_passes_its_work_through(url: str | None, days: int) -> None:
    done = run(f"""
        tracing.start({url!r}, "probe", {days})
        with tracing.root("turn", 1, session="s", a=1) as trace, tracing.span("m", "CHAIN", 1) as step:
            with tracing.chat({{"messages": [{{}}]}}) as call:
                call.answered({{}})
            step.gave(1); trace.failed("no"); tracing.tag(state="x")
        try:
            with tracing.root("turn", 1):
                raise KeyError("mine")
        except KeyError as mine:
            print(mine, "mlflow" in sys.modules)
    """)
    assert (done.stdout, done.stderr) == ("'mine' False\n", "")


def test_a_service_told_to_trace_without_the_package_stops_and_says_so() -> None:
    done = run("""
        sys.modules["mlflow"] = None
        tracing.start("http://127.0.0.1:1", "probe", 14)
        print("went on")
    """)
    assert done.returncode == 1 and done.stdout == ""
    assert "IG_MLFLOW_URL is set, and the package mlflow-tracing is not installed" in done.stderr


def test_a_server_that_answers_later_delays_no_start_and_is_traced_to_from_then_on() -> None:
    with serving() as server:
        server.late = 1  # MLflow would remember for good that it did not tell its version
        done = run(
            """
            import mlflow
            tracing.RETRY, began = 1.0, time.monotonic()
            tracing.start(url, "probe", 14)
            with tracing.root("early", None):
                pass
            print(time.monotonic() - began < 0.5)
            while not tracing.drained(0):
                time.sleep(0.05)
            with tracing.root("late", None):
                pass
            print(tracing.drained(5))
            """,
            server.url,
        )
        assert done.stdout == "True\nTrue\n", done.stderr
        assert [[span.name for span in spans] for spans in server.spans.values()] == [["late"]]
        assert len(server.traces) == 1 and server.paths.count("/version") == 2


@pytest.mark.parametrize("path", ["traces", "v1/traces"])  # all of a trace, or its steps alone
def test_a_server_that_fails_changes_nothing_and_the_log_says_so_without_the_text_it_quotes(path: str) -> None:
    with serving() as server:
        done = run(
            """
            import urllib.request
            from ig_common import logs
            logs.configure("probe")
            tracing.start(url, "probe", 14)
            while not tracing.drained(0):
                time.sleep(0.05)
            urllib.request.urlopen(url + "/version?fail=" + sys.argv[2])
            for _ in range(3):
                with tracing.root("turn", "SECRET-TEXT") as trace:
                    trace.gave("SECRET-TEXT")
            print("went on", tracing.drained(5))
            from mlflow.tracing.trace_manager import InMemoryTraceManager
            def broken():
                raise RuntimeError("SECRET-TEXT")
            InMemoryTraceManager.get_instance = broken  # OpenTelemetry tells of it, with the error's text
            with tracing.root("turn", None):
                print("and on")
            """,
            server.url,
            path,
        )
        assert "went on True" in done.stdout and "and on" in done.stdout
        assert "SECRET" not in done.stdout + done.stderr
        assert len(server.traces) == (0 if path == "traces" else 3) and not server.spans
        said = "a trace may lack steps: a warning in mlflow.tracing.export.mlflow_v3._log_spans"
        assert done.stdout.count(said) == 1  # not one for each step
        assert not [path for path in server.paths if "artifacts" in path]  # a file there is deleted at no age


@pytest.mark.parametrize(("hang", "bound"), [(None, 2.5), (60.0, 7.5)])
def test_an_exit_with_a_full_queue_waits_for_no_server(hang: float | None, bound: float) -> None:
    with serving() as server:
        code = """
            tracing.start(url, "probe", 14)
            while not tracing.drained(0):
                time.sleep(0.05)
            print("up", flush=True)
            sys.stdin.readline()
            for n in range(150):
                with tracing.root("turn", n):
                    pass
            print(time.time(), flush=True)
        """
        head = "import sys, time\nfrom ig_common import tracing\nurl = sys.argv[1]\n"
        command = [sys.executable, "-c", head + textwrap.dedent(code), server.url]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            assert process.stdin and process.stdout and process.stdout.readline() == "up\n"
            server.refuse |= set() if hang else {"/"}
            server.hang = hang or 0.1  # so that all of the queue would take 15 s
            process.stdin.write("\n")
            process.stdin.flush()
            began = float(process.stdout.readline())
            try:
                assert process.wait(began + bound - time.time()) == 0
            finally:
                process.kill()


def test_the_old_traces_of_its_own_project_are_deleted_a_hundred_at_a_call() -> None:
    with serving() as server:
        server.left += [100, 100, 7]
        done = run(
            """
            tracing.GAP = 0.05
            tracing.start(url, "probe", 3)
            while not tracing.drained(0):
                time.sleep(0.05)
            time.sleep(1)
            """,
            server.url,
        )
        assert done.returncode == 0
        now = time.time() * 1000
        assert [(one["experiment_id"], one["max_traces"]) for one in server.deletions] == [("7", 100)] * 3
        assert all(abs(now - 3 * 86400_000 - int(one["max_timestamp_millis"])) < 60_000 for one in server.deletions)


def test_a_deletion_that_failed_waits_for_the_next_round_and_each_is_told() -> None:
    assert tracing.SWEEP == 3600
    with serving() as server:
        server.late = 3
        server.refuse.add("delete-traces")
        done = run(
            """
            tracing.RETRY, tracing.SWEEP = 0.05, 0.4
            tracing.start(url, "probe", 3)
            while not tracing.drained(0):
                time.sleep(0.05)
            time.sleep(1)
            """,
            server.url,
        )
        tried = sum("delete-traces" in path for path in server.paths)
        assert done.returncode == 0 and 2 <= tried <= 3
        assert done.stderr.count("old traces were not deleted") == tried
        assert done.stderr.count("MLflow does not answer") == 1  # once for as long as it is waited for


def test_a_server_that_does_not_answer_is_asked_again_after_five_seconds() -> None:
    with serving() as server:
        server.late = 9
        done = run("tracing.start(url, 'probe', 3); time.sleep(2)", server.url)
        assert "MLflow does not answer, and is asked again every 5 s" in done.stderr


def test_what_ends_while_a_server_stops_is_sent_before_the_signal_ends_the_process() -> None:
    """The signal that ends uvicorn is raised once more when it has stopped, and takes the process with it: nothing that
    is left for the exit of the interpreter is run."""
    with serving() as server:
        code = """
            import atexit, signal, threading, uvicorn
            from ig_common import http
            atexit.register(print, "by itself")
            tracing.start(url, "probe", 14)
            while not tracing.drained(0):
                time.sleep(0.05)
            class Pool:
                def open(self): threading.Thread(target=turn).start()
                def close(self): pass
            def turn():
                while not serving.started:
                    time.sleep(0.05)
                with tracing.root("turn", 1, corpus_id="c"):
                    signal.raise_signal(signal.SIGTERM)
            app = http.create_app("t", "1", ready=lambda: True, metrics=lambda: "", pool=Pool())
            serving = uvicorn.Server(uvicorn.Config(app, port=0, log_config=None))
            serving.run()
        """
        server.hang = 0.2  # what is written takes a while, as it does on a busy machine
        done = run(code, server.url)
        assert done.returncode != 0 and "by itself" not in done.stdout, done.stderr
        assert [trace["tags"].get("corpus_id") for trace in server.traces.values()] == ["c"]


def test_the_process_connects_to_the_server_and_to_no_other_address() -> None:
    with serving() as server:
        done = run(
            """
            import socket
            seen, found, connect = set(), socket.getaddrinfo, socket.socket.connect
            def known(host, port):  # another one is refused here, so that a failing run sends nothing either
                seen.add(f"{host}:{port}")
                if host != "127.0.0.1":
                    raise OSError("not the server's")
            socket.getaddrinfo = lambda host, port, *more, **how: known(host, port) or found(host, port, *more, **how)
            socket.socket.connect = lambda self, to: known(*to[:2]) or connect(self, to)
            tracing.start(url, "probe", 14)
            while not tracing.drained(0):
                time.sleep(0.05)
            with tracing.root("turn", None):
                pass
            print(tracing.drained(5), *seen)
            """,
            server.url,
        )
        assert done.stdout == f"True {server.url.removeprefix('http://')}\n", done.stderr
