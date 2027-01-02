"""The corpus loader (02 §6.5): a directory, a file of records, or article titles fetched over a recorded transport,
registered through the ingestion API under one submission and sealed once none is waiting for the worker; and what a
file retires, sealed after them."""

import json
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
from ingestiontest import ROUTED, SPLITTING, STAND_IN, Gateway, page, run, sweep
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
        loader.load(client, "c", "source", [loader.Document("a", "a", b"text", "text/markdown")])


def lines(path: Path, *records: Any) -> Path:
    path.write_text("".join(json.dumps(one, ensure_ascii=False) + "\n" for one in records), encoding="utf-8")
    return path


def test_a_file_of_records_gives_a_text_of_its_own_line_or_of_the_file_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "texts").mkdir()
    (tmp_path / "texts" / "b.MD").write_bytes(b"# B")
    source = lines(
        tmp_path / "set.jsonl",
        {"external_id": "a", "title": "A", "text": "Перший, ü.", "metadata": {"date": "2024-01-02", "n": 1}},
        {"op": "retire", "external_id": "old"},
        {"external_id": "b", "title": "B", "path": "texts/b.MD"},
    )
    source.write_text("\ufeff\n" + source.read_text(encoding="utf-8") + "\n", encoding="utf-8")  # blank lines pass
    assert list(loader.jsonl(source)) == [
        loader.Document("a", "A", "Перший, ü.".encode(), "text/plain", {"date": "2024-01-02", "n": 1}),
        loader.Retirement("old"),
        loader.Document("b", "B", tmp_path / "texts" / "b.MD", "text/markdown"),  # read when it is registered
    ]
    monkeypatch.chdir(tmp_path)  # the file as a person names it
    assert [one.external_id for one in loader.jsonl(Path("set.jsonl"))] == ["a", "old", "b"]


TEXT = {"external_id": "a", "title": "A", "text": "x"}


@pytest.mark.parametrize(
    ("record", "said"),
    [
        ({"external_id": "a", "title": "A"}, "a `text` or a `path`"),
        (TEXT | {"path": "in.txt"}, "a `text` or a `path`"),
        ({"external_id": "a", "text": "x"}, "title"),
        ({"op": "delete", "external_id": "a"}, "op"),
        ({"op": "retire", "external_id": "a", "title": "A"}, "external_id alone"),
        ({"op": "retire"}, "external_id"),
        (TEXT | {"date": "2024-01-02"}, "date"),  # a slip for `metadata` is not lost in silence
        ([], "[^:] ?Input should be an object"),  # with no field to name
        ({"external_id": "a", "title": "A", "text": 7654321}, "text"),
        ({"external_id": "a", "title": "A", "path": "../out.txt"}, "outside"),
        ({"external_id": "a", "title": "A", "path": "gone.txt"}, "no file"),
        ({"external_id": "a", "title": "A", "path": "in.bin"}, "no file"),
        (TEXT | {"external_id": "first"}, "a second document"),
    ],
)
def test_a_line_that_is_no_record_stops_the_load_with_its_number(tmp_path: Path, record: Any, said: str) -> None:
    (tmp_path / "set").mkdir()
    for name in ("out.txt", "set/in.txt", "set/in.bin"):
        (tmp_path / name).write_bytes(b"text")
    source = lines(tmp_path / "set" / "set.jsonl", TEXT | {"external_id": "first"}, record)
    with pytest.raises(ValueError, match=f"line 2.*{said}") as wrong:
        list(loader.jsonl(source))
    assert "7654321" not in str(wrong.value)  # what is wrong, not the value


@pytest.mark.parametrize(
    "line", [b'{"external_id": ', '{"external_id": "a", "title": "é", "text": "x"}'.encode("latin-1")]
)
def test_a_line_of_no_json_or_of_another_encoding_is_named_after_the_good_ones(tmp_path: Path, line: bytes) -> None:
    source = lines(tmp_path / "set.jsonl", TEXT)
    source.write_bytes(source.read_bytes() + b"\n" + line)
    records = loader.jsonl(source)
    assert next(records) == loader.Document("a", "A", b"x", "text/plain")
    with pytest.raises(ValueError, match=r"^set\.jsonl, line 3: Invalid JSON: .*at column \d+$"):
        next(records)


def test_the_files_of_several_lines_are_looked_up_at_once_and_their_records_keep_the_file_s_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    several = threading.Barrier(4)  # broken after its time when the look-ups come one after another
    inside = loader.inside
    monkeypatch.setattr(loader, "inside", lambda *asked: several.wait(10) >= 0 and inside(*asked))
    (tmp_path / "a.txt").write_bytes(b"text")
    said = [{"external_id": str(number), "title": "A", "path": "a.txt"} for number in range(40)]
    records = list(loader.jsonl(lines(tmp_path / "set.jsonl", *said)))
    assert [record.external_id for record in records] == [str(number) for number in range(40)]


def test_a_link_that_leaves_the_file_s_folder_is_refused_as_a_path_that_does(tmp_path: Path) -> None:
    (tmp_path / "set").mkdir()
    (tmp_path / "out.txt").write_bytes(b"text")
    try:
        (tmp_path / "set" / "link.txt").symlink_to(tmp_path / "out.txt")
    except OSError:
        pytest.skip("this host gives no right to make a link")
    source = lines(tmp_path / "set" / "set.jsonl", {"external_id": "a", "title": "A", "path": "link.txt"})
    with pytest.raises(ValueError, match="outside"):
        list(loader.jsonl(source))


@needs_database
def test_what_a_file_retires_is_one_batch_after_its_documents_and_none_when_it_is_loaded_again(
    url: str, blobs: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain", "text/markdown"}, 400)
    texts = [{"external_id": n, "title": n, "text": f"Text {n}.", "metadata": {"kind": n}} for n in ("a", "b", "c")]
    gone = [{"op": "retire", "external_id": n} for n in ("a", "c")]
    source = lines(tmp_path / "set.jsonl", gone[0], *texts, gone[1])  # wherever its line stands

    def work(_: float) -> None:
        while run(url, blobs, Gateway()):
            pass
        sweep(url)

    def batches() -> list[Any]:
        with connect(url) as conn:
            query = "SELECT documents, chunks_added > 0, chunks_retired FROM ingestion.batches ORDER BY batch_seq"
            return conn.execute(query).fetchall()

    seal, stopped = loader.seal, []

    def once(*given: Any) -> Any:  # stopped between the deletions and their seal: at the second seal of the run
        stopped.append(1)
        if len(stopped) == 2:
            raise KeyboardInterrupt
        return seal(*given)

    with proxied(app) as client:
        monkeypatch.setattr(loader, "seal", once)
        with pytest.raises(KeyboardInterrupt):
            loader.load(client, "c", "set", loader.jsonl(source), work)
        assert batches() == [(3, True, 0)]
        monkeypatch.setattr(loader, "seal", seal)
        states = {"deleted": 2, "ready": 1}
        assert loader.load(client, "c", "set", loader.jsonl(source), work) == (states, [2])
        assert batches() == [(3, True, 0), (0, False, 2)]  # one batch of retirements
        assert loader.load(client, "c", "set", loader.jsonl(source), work) == (states, [])
        own = lines(
            tmp_path / "own.jsonl", texts[1] | {"external_id": "d", "text": "D."}, gone[0] | {"external_id": "d"}
        )
        assert loader.load(client, "c", "own", loader.jsonl(own), work) == ({"deleted": 1}, [3, 4])
        never = lines(tmp_path / "never.jsonl", {"op": "retire", "external_id": "b"}, gone[0] | {"external_id": "z"})
        with pytest.raises(ValueError, match="'z'"):  # never held: refused before anything is deleted
            loader.load(client, "c", "set", loader.jsonl(never), work)
    with connect(url) as conn:
        query = (
            "SELECT d.external_id, d.metadata, v.state FROM ingestion.documents d JOIN ingestion.document_versions v"
        )
        rows = conn.execute(query + " USING (document_id) ORDER BY 1").fetchall()
    assert rows == [
        (name, {"kind": kind}, state)
        for name, kind, state in (
            ("a", "a", "deleted"),
            ("b", "b", "ready"),
            ("c", "c", "deleted"),
            ("d", "b", "deleted"),
        )
    ]


@needs_database
def test_a_document_keeps_the_text_that_it_shares_with_one_the_source_retires(
    url: str, blobs: Path, tmp_path: Path
) -> None:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)

    def work(_: float) -> None:
        while run(url, blobs, Gateway()):
            pass
        sweep(url)

    def held() -> list[Any]:
        with connect(url) as conn:
            query = (
                "SELECT d.external_id, v.state, count(c.chunk_id) FILTER (WHERE c.retired_batch_seq IS NULL)"
                " FROM ingestion.documents d JOIN ingestion.document_versions v"
                " ON (v.document_id, v.document_version) = (d.document_id, d.current_version)"
                " LEFT JOIN ingestion.chunks c"
                " ON (c.document_id, c.document_version) = (v.document_id, v.document_version) GROUP BY 1, 2 ORDER BY 1"
            )
            return conn.execute(query).fetchall()

    def text(name: str, of: str) -> dict[str, str]:
        return {"external_id": name, "title": name, "text": f"Text {of}."}

    def gone(*names: str) -> list[dict[str, str]]:
        return [{"op": "retire", "external_id": name} for name in names]

    def loaded(*records: Any) -> tuple[dict[str, int], list[int]]:
        return loader.load(client, "c", "l", loader.jsonl(lines(tmp_path / "set.jsonl", *records)), work)

    with proxied(app) as client:
        renamed = [text("new", "one"), text("again", "one"), *gone("old")]
        first = [text("old", "one"), *renamed[:2], text("other", "two"), text("copy", "two")]
        assert loaded(*first) == ({"ready": 2, "duplicate": 3}, [1])
        before = held()
        with pytest.raises(ValueError, match="'again', 'new'"):  # not given by the source: their text would be lost
            loaded(*gone("other", "copy", "old"))
        assert held() == before  # refused before anything is deleted
        assert loaded(*renamed) == ({"ready": 1, "duplicate": 1, "deleted": 1}, [2])  # the text goes and comes at once
        after = held()
        assert after[0] == ("again", "duplicate", 0) and after[2:4] == [("new", "ready", 1), ("old", "deleted", 0)]
        assert loaded(*renamed) == ({"ready": 1, "duplicate": 1, "deleted": 1}, []) and held() == after
        with pytest.raises(ValueError, match="'again'"):  # its original is `new` by now, not `old`
            loaded(*gone("new"))
        assert held() == after
        assert loaded(renamed[1], *gone("new")) == ({"ready": 1, "deleted": 1}, [3])
        # a duplicate has nothing to delete, and does not come back in place of the original that goes with it
        assert loaded(text("copy", "two"), *gone("copy", "other")) == ({"deleted": 2}, [4])
        assert held() == [
            ("again", "ready", 1),
            ("copy", "duplicate", 0),
            ("new", "deleted", 0),
            ("old", "deleted", 0),
            ("other", "deleted", 0),
        ]


@needs_database
def test_a_document_that_the_api_refuses_is_named(url: str, blobs: Path) -> None:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(role_url(url, "ingestion"), blobs, 2**16, {"text/plain"}, 400)
    with proxied(app) as client, pytest.raises(httpx.HTTPStatusError, match="'empty'.*400"):
        loader.load(client, "c", "l", [loader.Document("empty", "E", b"", "text/plain")])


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
        loader.Document("Alpha", "Alpha", "Text of the first, ü.".encode(), "text/plain"),
        loader.Document("Beta", "Beta", b"Beta text.", "text/plain"),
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
        ready = loader.Listening(client)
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
        yield loader.Document(source.headers["User-Agent"], url, "|".join(titles).encode(), "text/plain")

    monkeypatch.setattr(loader, "load", load)
    monkeypatch.setattr(loader, "articles", articles)
    (tmp_path / "set").mkdir()
    (tmp_path / "set" / "a.txt").write_bytes(b"x")
    (tmp_path / "titles.txt").write_text("\ufeffOne\n\n  Two  \n", encoding="utf-8")
    lines(tmp_path / "set.jsonl", TEXT, {"op": "retire", "external_id": "b"})
    lines(tmp_path / "bad.jsonl", {"op": "retire"})
    monkeypatch.chdir(tmp_path / "set")
    monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", "--directory", "."])
    monkeypatch.delenv("IG_API_TOKEN", raising=False)
    with pytest.raises(SystemExit):  # no token for the proxy
        loader.main()
    monkeypatch.setenv("IG_API_TOKEN", "t1")
    titles = ["--titles", "../titles.txt", "--user-agent", "agent/2", "--source", STAND_IN]
    for given in (["--directory", "."], titles, ["--jsonl", "../set.jsonl"]):
        monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", *given])
        loader.main()
    assert loads == [
        ("c", "set", [loader.Document("a.txt", "a", Path("a.txt"), "text/plain")]),
        ("c", "titles.txt", [loader.Document("agent/2", STAND_IN, b"One|Two", "text/plain")]),
        ("c", "set.jsonl", [loader.Document("a", "A", b"x", "text/plain"), loader.Retirement("b")]),
    ]
    for given, ended in (("../bad.jsonl", "line 1"), ("../absent.jsonl", "^2$")):  # its words alone; a usage error
        monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", "--jsonl", given])
        with pytest.raises(SystemExit, match=ended):
            loader.main()
    assert len(loads) == 3

    def refused(*given: Any) -> Any:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(loader, "load", refused)
    for given, message in ((["--directory", "."], "refused"), (["--titles", "absent.txt"], "absent.txt")):
        monkeypatch.setattr(sys, "argv", ["loader", "http://api", "c", *given])
        with pytest.raises(SystemExit, match=message):
            loader.main()
