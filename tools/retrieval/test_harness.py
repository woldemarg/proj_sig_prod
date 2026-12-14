import json
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import harness
import numpy as np
import pytest
from ig_llm_gateway import embedder

PREFIX = harness.EMBEDDING["query_prefix"]


@pytest.fixture
def saved(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Two questions and their recorded vectors in place of the saved set."""
    r = SimpleNamespace(questions=[{"question": "a b"}, {"question": "c"}], q=np.array([[1.0, 0.0], [0.0, 1.0]]))
    monkeypatch.setattr(harness, "recorded", lambda: r)
    return r


def test_recall_counts_the_gold_passages_among_the_first_five() -> None:
    assert harness.recall(["p1", "p2", "p3", "p4", "p5", "g1"], ["g1", "p5"]) == 0.5


def test_the_paired_bootstrap_is_the_prototype_s() -> None:
    """The prototype's `paired_bootstrap` with seed 42 gives these numbers on these questions."""
    a = np.array([1, 0.5, 1, 0, 1, 1, 0, 0.5, 1, 0.5, 0, 1, 0.5])
    b = np.array([0.5, 0.5, 1, 0.5, 1, 0, 0, 0.5, 0, 0, 0, 0.5, 1])
    assert harness.paired(a, b) == pytest.approx({"delta": 5 / 26, "ci_low": -1 / 26, "ci_high": 11 / 26}, abs=1e-15)


def test_the_replay_file_keys_each_recorded_vector_by_the_text_the_gateway_sends(
    saved: SimpleNamespace, tmp_path: Path
) -> None:
    harness.replay(tmp_path / "replay.json")
    replayed = json.loads((tmp_path / "replay.json").read_text(encoding="utf-8"))
    assert replayed["model"] == "Qwen/Qwen3-Embedding-0.6B"
    assert replayed["vectors"] == {PREFIX + "a b": [1.0, 0.0], PREFIX + "c": [0.0, 1.0]}


@pytest.fixture
def server() -> Iterator[tuple[str, dict[str, list[float]], list[list[str]]]]:
    """The embeddings server's HTTP side, its model a table of vectors by text; it keeps every request's texts."""
    table: dict[str, list[float]] = {}
    asked: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        asked.append(texts)
        return [table[text] for text in texts]

    httpd = embedder.server(embed, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", table, asked
    httpd.shutdown()


@pytest.mark.parametrize(("live", "agree"), [([0.0, 1.0], True), ([0.0, 0.9985], True), ([0.14, 0.99], False)])
def test_a_servers_vectors_of_the_questions_agree_with_the_recorded_ones(
    saved: SimpleNamespace,
    server: tuple[str, dict[str, list[float]], list[list[str]]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    live: list[float],
    agree: bool,
) -> None:
    url, table, asked = server
    table.update({PREFIX + "a b": [1.0, 0.0], PREFIX + "c": live})
    monkeypatch.setattr(harness, "BATCH", 1)
    assert harness.vectors(url, tmp_path / "out.json") == (0 if agree else 1)
    assert asked == [[PREFIX + "a b"], [PREFIX + "c"]]  # as the gateway asks: the profile's prefix, then the question
    report = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert report == {
        "questions": 2,
        "mean_cosine": pytest.approx((1 + live[1]) / 2),
        "min_cosine": pytest.approx(live[1]),
        "agree": agree,
    }
