"""Where the agent's answers look over a corpus whose documents carry labels (tools/agent/labelled.py): the set that the
gate's runner asks, and what is read of the records."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import labelled
import places
import planted
import pytest
from agent_gate import Run
from gatetest import HAIKU, SIZE, TOOK
from navigationtest import written
from test_agent_gate import Service, run, spend  # noqa: F401  (fixtures)

TEXTS = {"place-1": "Which?", "place-2": "Які?"}


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The set of a corpus of two rubrics, one document of which has gone."""
    suite = [
        {"id": key, "language": language, "rubrics": rubrics, "sha256": hashlib.sha256(TEXTS[key].encode()).hexdigest()}
        for key, language, rubrics in (("place-1", "en", ["r-1"]), ("place-2", "uk", ["r-1", "r-2"]))
    ]
    (tmp_path / "set").mkdir()
    documents = [{"id": "a", "topic": "r-1"}, {"id": "b", "topic": "r-2"}, {"id": "gone", "topic": "r-2"}]
    held = {"suite.json": suite, "set/questions.json": TEXTS, "set/manifest.json": {"documents": documents}}
    held["set/documents.jsonl"] = documents[0]
    for name, of in held.items():
        (tmp_path / name).write_text(json.dumps(of), encoding="utf-8")
    monkeypatch.setattr(places, "LIFELONG", tmp_path / "suite.json")
    return tmp_path / "set"


def begun(folder: Path, monkeypatch: pytest.MonkeyPatch, *rows: tuple[Any, ...]) -> Path:
    """The folder of a run over a corpus of these chunks, begun."""

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_: object) -> None: ...

        def execute(self, query: str, _: Any) -> list[tuple[Any, ...]]:
            assert query == labelled.CURRENT
            return [*rows]

    monkeypatch.setattr(labelled.psycopg, "connect", lambda url: Connection())
    monkeypatch.setenv("IG_ADMIN_DATABASE_URL", "url")
    labelled.main("begin", "c", str(folder), str(folder.parent / "out"))
    return folder.parent / "out"


ROWS = (("a", "d-a", 1, 0, 9), ("a", "d-a", 2, 9, 20), ("b", "d-b", 3, 0, 9), ("other", "d-o", 4, 0, 9))


def test_a_run_is_given_the_questions_with_their_rubrics_and_what_gives_each_document_and_the_set_nothing(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = sorted(folder.iterdir())
    out = begun(folder, monkeypatch, *ROWS)
    assert sorted(folder.iterdir()) == held  # ingestion reads the set's folder, and no service reads an answer
    truth = json.loads((out / "truth.json").read_text("utf-8"))
    assert truth["papers"] == {"r-1": ["a"], "r-2": ["b", "gone"]}
    [first, second] = truth["questions"]
    assert (first["question"], first["rubrics"]) == ("Which?", ["r-1"]) and second["question"] == "Які?"
    assert json.loads((out / "where.json").read_text("utf-8")) == {
        "a": ["chunk:1", "chunk:2", "document:d-a"],
        "b": ["chunk:3", "document:d-b"],
        "other": ["chunk:4", "document:d-o"],
    }


def test_the_references_are_those_of_a_served_corpus(url: str, folder: Path, tmp_path: Path) -> None:
    g = written(url)
    labelled.begin(url, "c", folder, tmp_path / "out")
    where = json.loads((tmp_path / "out" / "where.json").read_text("utf-8"))
    assert {f"chunk:{one}" for one in (g.a0, g.a1, g.a2)} == {*where["a"][:-1]} and f"chunk:{g.b1}" not in where["b"]


def test_the_gate_s_runner_asks_the_set_as_it_was_begun(
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    run: Callable[..., Run],  # noqa: F811
) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    (tmp_path / "aside").mkdir()
    service, questions = (
        Service(tmp_path / "aside"),
        json.loads((out / "truth.json").read_text("utf-8"))["questions"],
    )
    run(service=service, questions={one["id"]: one for one in questions}).run([])
    assert sorted(question for _, question in service.asked) == ["Which?", "Які?"] and service.sessions == 2


def test_the_set_is_asked_as_a_suite_of_its_own(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    asked = list[Any]()
    monkeypatch.setattr(labelled, "ask", lambda *of: asked.extend(of))
    for name, value in {"API_URL": "http://a", "API_TOKEN": "t", "AGENT_DEBUG": str(folder)}.items():
        monkeypatch.setenv(f"IG_{name}", value)
    labelled.main("run", "c", HAIKU, str(folder / "spend.csv"), str(out), "off", "place-2")
    suite, of, begins, chosen = asked
    assert (suite, of, chosen) == ("agent-labelled", str(out), ["place-2"])
    assert (begins.corpus, begins.model, begins.at) == ("c", HAIKU, out / "off")
    assert planted.dataset(of)["sha256"]  # the run's record names what was asked


@pytest.mark.parametrize("marked", [True, False])
def test_an_answer_is_read_by_the_documents_that_it_cites_and_never_by_its_text(
    folder: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], marked: bool
) -> None:
    out = begun(folder, monkeypatch, *ROWS)
    (out / "agent-1").mkdir()
    (out / "agent-2").mkdir()  # begun, and nothing was asked
    second = "It is [chunk:2] and [chunk:3]." if marked else "It is [concept:7]."
    for key, text in {"place-1": "Secret [chunk:1], [chunk:4].", "place-2": second}.items():
        answer = {"text": text, "inclusions": [], "citations": [{"ref": "chunk:1"}], "partial": False, "removed": 0}
        step = {"kind": "tool", "tool": "search", "call": 1, "input": {"query": "x"}, "error": None, "refs": []} | SIZE
        turn = {"state": "answered", "answer": answer, "steps": [step], "usage": {"model": HAIKU, "calls": 1} | TOOK}
        turn |= {"error": None, "started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:30Z"}
        record = {"session": "s", "turn": turn, "calls": [TOOK], "usd": 0.01, "lost": 0}
        (out / "agent-1" / f"{key}.json").write_text(json.dumps(record), encoding="utf-8")
    (out / "run.json").write_text('{"suite": "agent-labelled"}', encoding="utf-8")
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")
    labelled.main("read", str(out))
    told, record = capsys.readouterr().out, json.loads((out / "run.json").read_text("utf-8"))
    assert record["usd"] == 0.02 and record["metrics"]["labelled"] == {
        "agent-1": {
            "place-1": {"documents": 1, "rubrics": [1, 1], "inside": [1, 2]},
            "place-2": {"documents": 2, "rubrics": [2, 2], "inside": [2, 2]}
            if marked
            else {"documents": 0, "rubrics": [0, 2], "inside": [0, 0]},
        }
    }
    assert record["metrics"]["arms"]["agent-1"]["support"] is None  # nothing was planted for a mark to bear
    assert "| place-1 | en | 1 | 1/1 | 1/2 |" in told and ("| place-2 | uk | 2 | 2/2 | 2/2 |" in told) == marked
    mean = "1.5 |  | 0.75 over 2" if marked else "0.5 |  | 0.50 over 1"  # an answer without such a mark has no share
    assert f"| 2 of 2, the mean |  | {mean} |" in told
    assert "| search | 2 |" in told and "Secret" not in told and "Which?" not in told and "agent-2" not in told
