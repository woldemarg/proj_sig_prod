"""The wave loader (`tools/compose/waves.py`) against a stand-in API, without a Compose project."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import waves


def test_a_directory_is_cut_into_contiguous_parts_in_path_order() -> None:
    assert waves.parts(list(range(10)), 4) == [[0, 1], [2, 3, 4], [5, 6], [7, 8, 9]]
    assert waves.parts(list(range(3)), 4) == [[], [0], [1], [2]]
    assert sum(waves.parts(list(range(37)), 4), []) == list(range(37))


class Stack:
    """The ingestion and navigation APIs of corpus `c`: a load seals one batch more; then, a read of the epochs at a
    time, the newest epoch reaches it, its run succeeds and, at the `serves_at`-th read, the run is served."""

    def __init__(self, serves_at: float = 4) -> None:
        self.pending, self.sealed, self.reads, self.serves_at = False, 0, 0, serves_at
        self.asked: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path.removeprefix("/v1/corpora/c"), request.method
        self.asked.append(f"{method} {path}")
        if method == "POST" and path == "/submissions":
            return httpx.Response(201, json={"submission_id": "s"})
        if method == "POST" and path == "/documents":
            self.pending = True
            return httpx.Response(201, json={"document_id": f"d{len(self.asked)}", "state": "processed"})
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
    documents = [(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(5)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", documents, 2, tmp_path, slept.append)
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
        waves.load(api, "c", [("a.txt", "a", b"text", "text/plain")], 1, tmp_path, lambda _: None, polls=2)
    assert not (tmp_path / "wave-1.json").exists()


def test_a_re_run_resumes_at_the_first_wave_without_its_file(tmp_path: Path) -> None:
    (tmp_path / "wave-1.json").write_text("{}", encoding="utf-8")  # read before a stop in wave 2
    stack = Stack()
    documents = [(f"{n:02d}.txt", f"{n:02d}", b"text", "text/plain") for n in range(4)]
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        waves.load(api, "c", documents, 2, tmp_path, lambda _: None)
    assert (tmp_path / "wave-1.json").read_text(encoding="utf-8") == "{}"  # not overwritten by a later state
    assert json.loads((tmp_path / "wave-2.json").read_text(encoding="utf-8"))["documents"] == {"processed": 2}
    assert stack.asked.count("POST /submissions") == 1  # wave 1 is not loaded again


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
