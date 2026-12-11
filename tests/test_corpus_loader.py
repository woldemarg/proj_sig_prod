"""The corpus loader (02 §6.5): a directory, or article titles fetched over a recorded transport, registered through
the ingestion API under one submission and sealed once none is waiting for the worker."""

import sys
import threading
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from ig_common.worker import LeaseLost, Task
from ig_ingestion import api, loader
from ingestiontest import ROUTED, SPLITTING, Gateway, run, sweep
from pgtest import connect, needs_database, role_url
from pipelinetest import bind

QUERY = {
    "action": "query",
    "format": "json",
    "formatversion": "2",
    "prop": "extracts|pageprops",
    "ppprop": "disambiguation",
    "explaintext": "1",
    "redirects": "1",
}
STAND_IN = "http://source.test/w/api.php"  # the source's address as a deployment names it


def page(title: str, **fields: Any) -> httpx.Response:
    """The source's answer for one title, in its API's shape."""
    return httpx.Response(200, json={"batchcomplete": True, "query": {"pages": [{"ns": 0, "title": title} | fields]}})


def proxied(app: FastAPI) -> TestClient:
    """The API as the loader reaches it: behind the proxy, which sets the identity of the loader's token."""
    return TestClient(app, headers={"X-User-Id": "dev-operator", "X-User-Roles": "operator"})


@needs_database
def test_a_directory_loaded_again_finishes_what_a_stopped_run_left_and_then_registers_nothing_new(
    url: str, blobs: Path, tmp_path: Path
) -> None:
    source = tmp_path / "source"
    (source / "part").mkdir(parents=True)
    text = "First synthetic text.\n\nIts second paragraph, ü."
    (source / "copy.txt").write_text(text, encoding="utf-8")
    (source / "one.txt").write_text(text, encoding="utf-8")  # a duplicate of copy.txt, registered after it
    (source / "bad.txt").write_bytes(b"\xff not UTF-8")  # its job dies at parse; the sweep fails it
    (source / "part" / "two.MD").write_text("# Heading\n\nSynthetic markup.", encoding="utf-8")
    (source / "skipped.bin").write_bytes(b"\x00\x01")
    (source / "folder.txt").mkdir()
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    # a seal adds at most two chunks: copy.txt has two, two.MD one, so the corpus is sealed in two batches
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain", "text/markdown"}, 2)
    waits: list[float] = []

    def work(seconds: float) -> None:  # while the loader waits, the worker runs its jobs, then its sweep
        waits.append(seconds)
        while run(url, blobs, Gateway()):
            pass
        sweep(url)

    def stop(seconds: float) -> None:  # the loader is stopped while it waits, after the jobs and before the sweep
        while run(url, blobs, Gateway()):
            pass
        raise KeyboardInterrupt

    with proxied(app) as client:
        with pytest.raises(KeyboardInterrupt):
            loader.load(client, "c", "source", loader.directory(source), stop)
        # every repeat answers 200, and bad.txt is still `processing`: the second run waits for it, then seals
        states = {"ready": 2, "duplicate": 1, "failed": 1}
        assert loader.load(client, "c", "source", loader.directory(source), work) == (states, [1, 2])
        assert waits == [loader.POLL]
        assert loader.load(client, "c", "source", loader.directory(source), work) == (states, [])
        assert waits == [loader.POLL]
    with connect(url) as conn:
        documents = conn.execute(
            "SELECT external_id, title, media_type, v.state, current_version, s.label FROM ingestion.documents d"
            " JOIN ingestion.document_versions v"
            " ON (v.document_id, v.document_version) = (d.document_id, d.current_version)"
            " JOIN ingestion.submissions s USING (submission_id) ORDER BY external_id"
        ).fetchall()
        submissions = conn.execute("SELECT label FROM ingestion.submissions").fetchall()
        sealed = conn.execute("SELECT batch_seq, documents FROM ingestion.batches ORDER BY 1").fetchall()
    assert documents == [
        ("bad.txt", "bad", "text/plain", "failed", 1, "source"),
        ("copy.txt", "copy", "text/plain", "ready", 1, "source"),
        ("one.txt", "one", "text/plain", "duplicate", 1, "source"),
        ("part/two.MD", "two", "text/markdown", "ready", 1, "source"),
    ]
    assert submissions == [("source",)] * 3
    assert sealed == [(1, 1), (2, 1)]


@needs_database
def test_a_registration_the_api_refuses_stops_the_loader(url: str, blobs: Path) -> None:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with proxied(app) as client, pytest.raises(httpx.HTTPStatusError, match="415.*unsupported_media_type"):
        loader.load(client, "c", "source", [("a", "a", b"text", "text/markdown")])


def test_titles_are_fetched_with_the_prototypes_delays_and_one_that_fails_every_retry_is_skipped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers = {
        "alpha": [page("Alpha", pageid=1, extract="Text of the first, ü.")],  # the source resolves the title
        "Beta": [httpx.Response(503), page("Beta", pageid=2, extract="Beta text.")],
        "Gamma": [page("Gamma", missing=True)] * 3,
        "Delta": [page("Delta", pageid=4, extract="One of:", pageprops={"disambiguation": ""})] * 3,
        "Epsilon": [httpx.Response(200, json={"error": {"code": "maxlag"}}), httpx.Response(200, text="<html>")] * 2,
    }
    asked: list[str] = []

    def source(request: httpx.Request) -> httpx.Response:
        assert str(request.url.copy_with(query=None)) == loader.SOURCE
        params = dict(request.url.params)
        asked.append(params.pop("titles"))
        assert params == QUERY
        return answers[asked[-1]].pop(0)

    slept: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        fetched = list(loader.articles(client, list(answers), slept.append))
    assert fetched == [
        ("Alpha", "Alpha", "Text of the first, ü.".encode(), "text/plain"),
        ("Beta", "Beta", b"Beta text.", "text/plain"),
    ]
    assert asked == ["alpha", "Beta", "Beta"] + ["Gamma"] * 3 + ["Delta"] * 3 + ["Epsilon"] * 3
    assert slept == [1.5, 3.0] + [1.5, 3.0, 6.0] * 3
    # only the loader's lines: a logging handler an earlier test left behind may write to stderr too
    reported = [line for line in capsys.readouterr().err.splitlines() if line.startswith("skipped ")]
    assert reported[:2] == [
        "skipped 'Gamma': LookupError('no article under this title')",
        "skipped 'Delta': LookupError('a disambiguation page')",
    ]
    assert reported[2].startswith("skipped 'Epsilon': ") and len(reported) == 3


def test_a_429_is_waited_as_long_as_the_source_asks_within_a_bound_and_otherwise_spends_a_try() -> None:
    answers = {
        "Alpha": [  # two waits the source names, within the bound: no try spent; none shorter than the pause
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(429, headers={"Retry-After": "0"}),
            page("Alpha", pageid=1, extract="Alpha text."),
        ],
        "Beta": [  # a wait beyond the bound, and one the source does not name: a try each
            httpx.Response(429, headers={"Retry-After": str(loader.WAIT + 1)}),
            httpx.Response(429),
            page("Beta", pageid=2, extract="Beta text."),
        ],
    }
    asked: list[str] = []

    def source(request: httpx.Request) -> httpx.Response:
        assert str(request.url.copy_with(query=None)) == STAND_IN
        asked.append(request.url.params["titles"])
        return answers[asked[-1]].pop(0)

    slept: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        fetched = list(loader.articles(client, list(answers), slept.append, STAND_IN))
    assert [title for title, *_ in fetched] == ["Alpha", "Beta"]
    assert asked == ["Alpha"] * 3 + ["Beta"] * 3
    assert slept == [7.0, 1.5, 1.5, 3.0, 6.0]


def test_a_source_that_asks_for_no_wait_without_end_is_asked_a_bounded_number_of_times() -> None:
    asked: list[str] = []

    def source(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["titles"])
        return httpx.Response(429, headers={"Retry-After": "0"})

    slept: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(source)) as client:
        failure = loader.fetch(client, "Alpha", slept.append, STAND_IN, first=True)
    assert isinstance(failure, httpx.HTTPStatusError)
    waits = int(loader.WAIT / loader.DELAY)  # each at least the pause, until the title's bound; then a try each
    assert len(asked) == waits + loader.RETRIES
    assert slept == [loader.DELAY] * waits + [loader.DELAY * 2, loader.DELAY * 4]


def test_the_load_worker_is_ready_once_the_services_own_api_has_answered() -> None:
    answers: list[Exception | httpx.Response] = [httpx.ConnectError("not listening yet"), httpx.Response(200)]
    asked: list[str] = []

    def api(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    with httpx.Client(transport=httpx.MockTransport(api), base_url="http://127.0.0.1:8181") as client:
        ready = loader.listening(client)
        assert [ready(), ready(), ready()] == [False, True, True]
    assert asked == ["/health", "/health"]  # not asked again once it has answered


def test_a_pause_of_the_load_job_ends_as_soon_as_its_lease_is_lost() -> None:
    lost = threading.Event()
    task = Task({"job_id": "j"}, None, lost, "ingestion", "w", None)  # type: ignore[arg-type]
    loader.pause(task, 0.01)  # the lease holds: the whole pause
    threading.Timer(0.2, lost.set).start()
    started = time.monotonic()
    with pytest.raises(LeaseLost):
        loader.pause(task, 600)
    assert time.monotonic() - started < 10


def test_the_command_line_labels_its_submission_reads_titles_and_ends_on_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loads: list[tuple[str, str, list[loader.Document]]] = []

    def load(api: httpx.Client, corpus_id: str, label: str, documents: Iterable[loader.Document]) -> Any:
        assert api.headers["Authorization"] == "Bearer t1" and "X-User-Id" not in api.headers
        loads.append((corpus_id, label, list(documents)))
        return {}, []

    def articles(source: httpx.Client, titles: list[str], url: str) -> Iterator[loader.Document]:
        yield source.headers["User-Agent"], url, "|".join(titles).encode(), "text/plain"

    monkeypatch.setattr(loader, "load", load)
    monkeypatch.setattr(loader, "articles", articles)
    (tmp_path / "set").mkdir()
    (tmp_path / "set" / "a.txt").write_bytes(b"x")
    (tmp_path / "titles.txt").write_text("\ufeffOne\n\n  Two  \n", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "set")
    monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", "--directory", "."])
    monkeypatch.delenv("IG_API_TOKEN", raising=False)
    with pytest.raises(SystemExit):  # no token for the proxy
        loader.main()
    monkeypatch.setenv("IG_API_TOKEN", "t1")
    titles = ["--titles", "../titles.txt", "--user-agent", "agent/2", "--source", STAND_IN]
    for given in (["--directory", "."], titles):
        monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", *given])
        loader.main()
    assert loads == [
        ("c", "set", [("a.txt", "a", b"x", "text/plain")]),
        ("c", "titles.txt", [("agent/2", STAND_IN, b"One|Two", "text/plain")]),
    ]

    def refused(*given: Any) -> Any:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(loader, "load", refused)
    for given, message in ((["--directory", "."], "refused"), (["--titles", "absent.txt"], "absent.txt")):
        monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", *given])
        with pytest.raises(SystemExit, match=message):
            loader.main()
