import json
from pathlib import Path
from types import SimpleNamespace

import harness
import numpy as np
import pytest

PROFILES = json.loads(harness.PROFILES.read_text(encoding="utf-8"))
PREFIX = next(p["config"]["query_prefix"] for p in PROFILES if p["kind"] == "embedding")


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


@pytest.mark.parametrize(("live", "agree"), [([0.0, 1.0], True), ([0.14, 0.99], False)])
def test_live_vectors_agree_with_the_recorded_ones_under_the_profile_s_prefix(
    saved: SimpleNamespace, tmp_path: Path, live: list[float], agree: bool
) -> None:
    served = tmp_path / "served.jsonl"
    lines = [
        {"text": "probe", "vector": [1.0, 0.0]},  # the gateway's start-up probe: no question
        {"text": PREFIX + "a b", "vector": [1.0, 0.0]},
        {"text": PREFIX + "c", "vector": live},
        {"text": "c", "vector": [0.0, 1.0]},  # a question without the prefix bytes is no question
    ]
    served.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    assert harness.vectors(served, tmp_path / "out.json") == (0 if agree else 1)
    report = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert (report["questions"], report["unknown_texts"], report["agree"]) == (2, ["c", "probe"], agree)


def test_a_log_without_any_question_does_not_agree(saved: SimpleNamespace, tmp_path: Path) -> None:
    served = tmp_path / "served.jsonl"
    served.write_text(json.dumps({"text": "a b", "vector": [1.0, 0.0]}) + "\n", encoding="utf-8")  # no prefix bytes
    assert harness.vectors(served, tmp_path / "out.json") == 1
    report = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert (report["questions"], report["unknown_texts"], report["agree"]) == (0, ["a b"], False)
