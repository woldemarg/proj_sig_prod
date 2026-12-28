"""The wave loader (`tools/compose/waves.py`) against a stand-in API, without a Compose project."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import waves
from ig_ingestion import loader


def test_a_directory_is_cut_into_contiguous_parts_in_path_order() -> None:
    assert waves.parts(list(range(10)), 4) == [[0, 1], [2, 3, 4], [5, 6], [7, 8, 9]]
    assert waves.parts(list(range(3)), 4) == [[], [0], [1], [2]]
    assert sum(waves.parts(list(range(37)), 4), []) == list(range(37))


def test_every_directory_is_cut_into_its_waves_in_the_order_given(tmp_path: Path) -> None:
    for name, files in (("a", ["1", "2", "3"]), ("b", ["4"])):
        (tmp_path / name).mkdir()
        for file in files:
            (tmp_path / name / f"{file}.txt").write_text(file, encoding="utf-8")

    def titles(directories: list[str], count: int) -> list[list[str]]:
        found = waves.waves_of([tmp_path / name for name in directories], count)
        return [[title for _, title, *_ in wave] for wave in found]

    assert titles(["a"], 1) == [["1", "2", "3"]]
    assert titles(["a"], 2) == [["1"], ["2", "3"]]
    assert titles(["a", "b"], 1) == [["1", "2", "3"], ["4"]]  # a directory a wave, as a step's load names them
    assert titles(["a", "b"], 2) == [["1"], ["2", "3"], [], ["4"]]  # whatever the number of directories


def test_a_directory_is_one_wave_unless_waves_says_otherwise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "a").mkdir()
    for file in ("1", "2"):
        (tmp_path / "a" / f"{file}.txt").write_text(file, encoding="utf-8")
    loaded: list[list[list[Any]]] = []
    monkeypatch.setenv("IG_API_TOKEN", "token")
    monkeypatch.setattr(waves, "load", lambda api, corpus, found, out, **_: loaded.append(found))
    for more in ([], ["--waves", "2"]):
        monkeypatch.setattr(
            "sys.argv", ["waves.py", "http://stack", "c", str(tmp_path / "a"), str(tmp_path / "out"), *more]
        )
        waves.main()
    assert [len(found) for found in loaded] == [1, 2]


def guarded(slept: list[float]) -> Callable[[float], None]:
    """A sleep that records its waits and fails a wait without end."""

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        assert len(slept) < 1000, "a wait without end"

    return sleep


class Stack:
    """The ingestion and navigation APIs of corpus `c`: a load or a deletion seals one batch more; then, a read of the
    epochs at a time, the newest epoch reaches it, its run succeeds and, at the `serves_at`-th read, the run is served.
    The documents' list comes in pages of two, whatever the limit asked; a document stays in `state`."""

    def __init__(self, serves_at: float = 4, state: str = "processed") -> None:
        self.pending, self.sealed, self.reads, self.serves_at, self.state = False, 0, 0, serves_at, state
        self.asked: list[str] = []
        self.titles: dict[str, bytes] = {}  # each document's title by its id, in registration order
        self.given: list[tuple[str, bytes]] = []  # what was registered: its external id and its text

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path.removeprefix("/v1/corpora/c"), request.method
        self.asked.append(f"{method} {path}")
        if method == "POST" and path == "/submissions":
            return httpx.Response(201, json={"submission_id": "s"})
        if method == "POST" and path == "/documents":
            self.pending, document = True, f"d{len(self.asked)}"
            sent = request.read()
            [self.titles[document]] = re.findall(rb'name="title"\r\n\r\n(.*?)\r\n', sent)
            [known] = re.findall(rb'name="external_id"\r\n\r\n(.*?)\r\n', sent)
            [text] = re.findall(rb'name="file".*?\r\n\r\n(.*)\r\n--', sent, re.S)
            self.given.append((known.decode(), text))
            return httpx.Response(201, json={"document_id": document, "state": self.state})
        if method == "GET" and path.startswith("/documents/"):
            return httpx.Response(200, json={"state": self.state})
        if method == "GET" and path == "/documents":
            ids, after = list(self.titles), request.url.params.get("cursor")
            start = ids.index(after) + 1 if after else 0
            page = [{"document_id": d, "title": self.titles[d].decode()} for d in ids[start : start + 2]]
            more = page[-1]["document_id"] if start + 2 < len(ids) else None
            return httpx.Response(200, json={"items": page, "next_cursor": more})
        if method == "DELETE" and path.startswith("/documents/"):
            self.pending = True
            return httpx.Response(202)
        if path == "/batches:seal":
            if not self.pending:
                return httpx.Response(204)
            self.pending, self.sealed, self.reads = False, self.sealed + 1, 0
            return httpx.Response(200, json={"batch_seq": self.sealed})
        if path == "/status":
            return httpx.Response(200, json={"newest_batch_seq": self.sealed})
        if path == "/status/epochs":
            self.reads += 1
            run = {"run_id": "r", "status": "succeeded" if self.reads > 2 else "running"}
            run["served"] = self.reads >= self.serves_at
            item = {"epoch": self.sealed, "through_batch_seq": self.sealed - (self.reads == 1), "run": run}
            return httpx.Response(200, json={"items": [item], "next_cursor": None})
        if path in ("/health-report", "/map"):
            return httpx.Response(200, json={"read": path, "params": dict(request.url.params)})
        return httpx.Response(404, json={"error": path})


def test_each_wave_is_loaded_then_waits_for_the_served_run_on_its_newest_batch(tmp_path: Path) -> None:
    stack, slept = Stack(), []
    documents = [loader.Document(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(5)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, slept.append)
    for n, count in ((1, 2), (2, 3)):
        found = json.loads((tmp_path / f"wave-{n}.json").read_text(encoding="utf-8"))
        assert found["wave"] == n and found["documents"] == {"processed": count} and found["sealed"] == [n]
        assert found["epoch"]["through_batch_seq"] == found["status"]["newest_batch_seq"] == n
        assert found["epoch"]["run"]["served"] and found["map"]["read"] == "/map"
        assert found["health"] == {"read": "/health-report", "params": {"run_id": "r"}}  # the served run's
    reads = [ask for ask in stack.asked if ask.endswith("/status/epochs")]
    assert len(reads) == 8 and slept == [waves.POLL] * 6  # three reads waiting, the fourth served, each wave
    assert stack.asked.index("POST /submissions", 1) > stack.asked.index("GET /map")  # wave 2 after wave 1's map


def test_a_wave_whose_run_is_not_served_in_time_stops_the_load(tmp_path: Path) -> None:
    stack = Stack(serves_at=float("inf"))
    with (
        httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api,
        pytest.raises(SystemExit, match="wave 1"),
    ):
        waves.load(api, "c", [[loader.Document("a.txt", "a", b"text", "text/plain")]], tmp_path, guarded([]), polls=2)
    assert not (tmp_path / "wave-1.json").exists()


def test_a_retirement_whose_run_is_not_served_in_time_stops_the_load(tmp_path: Path) -> None:
    (tmp_path / "wave-1.json").write_text("{}", encoding="utf-8")  # read before a stop
    stack = Stack(serves_at=float("inf"))
    stack.titles = {"d1": b"a"}
    with (
        httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api,
        pytest.raises(SystemExit, match="retirement: not served within"),
    ):
        waves.load(
            api, "c", [[loader.Document("a.txt", "a", b"text", "text/plain")]], tmp_path, guarded([]), 2, (1, ["a"])
        )
    assert "DELETE /documents/d1" in stack.asked and not (tmp_path / "retirement.json").exists()


def test_a_wave_whose_documents_are_never_processed_stops_the_load_within_the_same_deadline(tmp_path: Path) -> None:
    stack, slept = Stack(state="registered"), list[float]()  # the worker claims nothing: its model server is away
    with (
        httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api,
        pytest.raises(SystemExit, match="wave 1: not served within 0.5 minutes"),
    ):
        waves.load(
            api, "c", [[loader.Document("a.txt", "a", b"text", "text/plain")]], tmp_path, guarded(slept), polls=3
        )
    assert 0 < sum(slept) <= 3 * waves.POLL and not any(ask.endswith("/status/epochs") for ask in stack.asked)
    assert not (tmp_path / "wave-1.json").exists()


def test_a_re_run_resumes_at_the_first_wave_without_its_file(tmp_path: Path) -> None:
    (tmp_path / "wave-1.json").write_text("{}", encoding="utf-8")  # read before a stop in wave 2
    stack = Stack()
    documents = [loader.Document(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(4)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, lambda _: None)
    assert (tmp_path / "wave-1.json").read_text(encoding="utf-8") == "{}"  # not overwritten by a later state
    assert json.loads((tmp_path / "wave-2.json").read_text(encoding="utf-8"))["documents"] == {"processed": 2}
    assert stack.asked.count("POST /submissions") == 1  # wave 1 is not loaded again


def test_a_retirement_after_a_wave_deletes_its_titles_seals_them_as_one_batch_and_waits_for_its_served_run(
    tmp_path: Path,
) -> None:
    stack = Stack()
    documents = [loader.Document(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(5)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, lambda _: None, retire=(1, ["01", "00"]))
    found = json.loads((tmp_path / "retirement.json").read_text(encoding="utf-8"))
    assert found["after"] == 1 and found["documents"] == {"deleted": 2} and found["sealed"] == [2]
    assert found["epoch"]["through_batch_seq"] == 2 and found["epoch"]["run"]["served"]
    deleted = [ask for ask in stack.asked if ask.startswith("DELETE")]
    assert deleted == [f"DELETE /documents/{d}" for d in list(stack.titles)[1::-1]]  # in the titles' order
    assert stack.asked.index(deleted[-1]) < stack.asked.index("POST /submissions", 1)  # before wave 2 is loaded
    assert json.loads((tmp_path / "wave-2.json").read_text(encoding="utf-8"))["sealed"] == [3]
    asked = len(stack.asked)
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, lambda _: None, retire=(1, ["01", "00"]))
    assert len(stack.asked) == asked  # a re-run with every file written loads, deletes and seals nothing


def test_a_retirement_after_a_later_wave_finds_its_titles_on_every_page_of_the_list(tmp_path: Path) -> None:
    stack = Stack()
    documents = [loader.Document(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(5)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, lambda _: None, retire=(2, ["04", "00"]))
    ids = list(stack.titles)
    deleted = [ask for ask in stack.asked if ask.startswith("DELETE")]
    assert deleted == [f"DELETE /documents/{ids[4]}", f"DELETE /documents/{ids[0]}"]  # "04" is on the third page
    assert stack.asked.index(deleted[0]) > stack.asked.index("POST /submissions", 1)  # after wave 2 is loaded
    assert json.loads((tmp_path / "retirement.json").read_text(encoding="utf-8"))["after"] == 2


@pytest.mark.parametrize(("names", "titles", "wrong"), [(["a"], ["a", "zz"], "zz"), (["a", "a"], ["a"], "a")])
def test_a_title_with_no_single_document_stops_the_retirement_before_any_deletion(
    tmp_path: Path, names: list[str], titles: list[str], wrong: str
) -> None:
    stack = Stack()
    documents = [loader.Document(f"{n}.txt", name, b"text", "text/plain") for n, name in enumerate(names)]
    with (
        httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api,
        pytest.raises(SystemExit, match=f"'{wrong}'"),
    ):
        waves.load(api, "c", [documents], tmp_path, lambda _: None, retire=(1, titles))
    assert not [ask for ask in stack.asked if ask.startswith("DELETE")]
    assert not (tmp_path / "retirement.json").exists()


@pytest.mark.parametrize(
    ("after", "refusal"), [([], "--retire and --after go together"), (["--after", "5"], "--after names no wave")]
)
def test_a_retirement_without_its_wave_is_refused_before_anything_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], after: list[str], refusal: str
) -> None:
    monkeypatch.setenv("IG_API_TOKEN", "token")
    argv = ["waves.py", "http://stack", "c", str(tmp_path), str(tmp_path / "out"), "--retire", str(tmp_path / "t.json")]
    monkeypatch.setattr("sys.argv", argv + after)  # one directory, one wave by default
    with pytest.raises(SystemExit):
        waves.main()
    assert refusal in capsys.readouterr().err


def test_each_served_step_is_handed_to_each_before_its_file_is_written(tmp_path: Path) -> None:
    stack, seen = Stack(), []

    def each(found: dict[str, Any]) -> dict[str, Any]:
        seen.append((found["wave"], found["epoch"]["epoch"], found["map"]["read"]))  # what the step read, all of it
        return {"statistics": {"wave": found["wave"]}}

    documents = [loader.Document(f"{n}.txt", f"{n}", b"text", "text/plain") for n in range(4)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", waves.parts(documents, 2), tmp_path, lambda _: None, each=each)
    assert seen == [(1, 1, "/map"), (2, 2, "/map")]
    assert json.loads((tmp_path / "wave-2.json").read_text(encoding="utf-8"))["statistics"] == {"wave": 2}


def test_a_step_whose_each_fails_writes_no_file(tmp_path: Path) -> None:
    def broken(found: dict[str, Any]) -> dict[str, Any]:
        raise SystemExit("no frame")

    with (
        httpx.Client(base_url="http://stack", transport=httpx.MockTransport(Stack())) as api,
        pytest.raises(SystemExit, match="no frame"),
    ):
        waves.load(
            api, "c", [[loader.Document("a.txt", "a", b"text", "text/plain")]], tmp_path, lambda _: None, each=broken
        )
    assert not (tmp_path / "wave-1.json").exists()


def test_an_epoch_that_does_not_reach_the_newest_batch_is_not_the_wave_s() -> None:
    def epochs(item: dict[str, Any]) -> httpx.MockTransport:
        def answer(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/status"):
                return httpx.Response(200, json={"newest_batch_seq": 4})
            return httpx.Response(200, json={"items": [item] if item else [], "next_cursor": None})

        return httpx.MockTransport(answer)

    served = {"run_id": "r", "status": "succeeded", "served": True}
    for item, ready in (
        ({"epoch": 3, "through_batch_seq": 4, "run": served}, True),
        ({"epoch": 3, "through_batch_seq": 3, "run": served}, False),
        ({"epoch": 3, "through_batch_seq": 4, "run": served | {"served": False}}, False),
        ({"epoch": 3, "through_batch_seq": 4, "run": served | {"status": "failed"}}, False),
        ({"epoch": 3, "through_batch_seq": 4, "run": None}, False),
        ({}, False),
    ):
        with httpx.Client(base_url="http://stack", transport=epochs(item)) as api:
            assert (waves.served(api, "c") is not None) is ready, item
