"""A synthetic corpus's way into a deployment, and what it shows before a model is asked (tools/agent/ready.py)."""

import json
import subprocess
import sys
from importlib.resources import files
from pathlib import Path
from typing import Any

import httpx
import pytest
import ready
from planted import DESIGN, EVALS, built
from score import score

NAMES = {
    "a": {"label": "organization", "form": "Orvel Works", "forms": [["orvel"]]},
    "v": {"label": "value", "form": "417", "forms": [["417"]], "exact": True},
}
TEXT = "Orvel Works holds 417. Orvel Works is far."
FACTS = {"f1": {"document": "one", "start": 0, "end": 22}, "f2": {"document": "one", "start": 23, "end": 42}}


def test_it_runs_as_its_head_says() -> None:
    run = subprocess.run([sys.executable, ready.__file__], capture_output=True, text=True)
    assert "missing 3 required positional arguments" in run.stderr


def test_a_sentence_is_given_by_the_chunks_that_hold_it_whole() -> None:
    chunks = [("one", "d", 1, 0, 25), ("one", "d", 2, 10, 42), ("one", "d", 3, 24, 42), ("two", "e", 4, 0, 99)]
    truth = {"facts": FACTS}
    assert ready.where(truth, chunks) == {"f1": {"chunk:1", "document:d"}, "f2": {"chunk:2", "document:d"}}
    assert ready.where(truth, chunks[2:]) == {"f1": set(), "f2": set()}


def test_a_topic_is_given_by_every_chunk_of_its_papers() -> None:
    chunks = [("one", "d", 1, 0, 25), ("one", "d", 2, 25, 42), ("two", "e", 4, 0, 99), ("three", "f", 5, 0, 9)]
    given = ready.where({"facts": {}, "papers": {"glass": ["one", "two"], "glass, melting": ["two"]}}, chunks)
    assert given["glass"] == {"chunk:1", "chunk:2", "chunk:4", "document:d", "document:e"}
    assert given["glass, melting"] == {"chunk:4", "document:e"}


def test_a_name_is_linked_by_an_entity_of_that_name_in_that_chunk() -> None:
    truth, documents = {"names": NAMES, "facts": FACTS}, [{"external_id": "one", "text": TEXT}]
    given = {"f1": {"chunk:1", "document:d"}, "f2": {"chunk:2", "document:d"}}
    none = {"cyrillic": [0, 0], "apart": [0, 0]}
    assert ready.linked(truth, documents, given, [(1, "Orvel Works"), (2, "Orvel")]) == {"latin": [2, 2]} | none
    links = [(1, "ORVEL"), (2, "Korvel Works"), (3, "Orvel")]
    assert ready.linked(truth, documents, given, links) == {"latin": [1, 2]} | none


def test_a_name_in_cyrillic_is_counted_by_itself_and_by_whether_its_cases_have_one_lemma() -> None:
    twice = NAMES["a"] | {"other": "Орвел", "forms": [["orvel"], ["орвел"]]}
    apart = {"label": "device", "form": "Bistan press", "other": "Бістан", "forms": [["бістан"]], "apart": True}
    text = "Orvel Works. Для Орвела. За Бістаном."
    facts = {"f1": {"document": "one", "start": 0, "end": len(text)}}
    truth, given = {"names": {"a": twice, "b": apart}, "facts": facts}, {"f1": {"chunk:1"}}
    found = ready.linked(truth, [{"external_id": "one", "text": text}], given, [(1, "Орвела")])
    assert found == {"latin": [1, 1], "cyrillic": [0, 0], "apart": [0, 1]}  # what stands in both is counted once
    text = text[13:]
    facts["f1"]["end"] = len(text)
    found = ready.linked(truth, [{"external_id": "one", "text": text}], given, [(1, "Орвела"), (1, "Бістаном")])
    assert found == {"latin": [0, 0], "cyrillic": [1, 1], "apart": [1, 1]}


def test_the_scorer_is_wrong_on_a_question_whose_sentence_no_chunk_holds() -> None:
    _, truth = built(**DESIGN["corpora"]["dev"])
    given = {key: {f"chunk:{n}", "document:0"} for n, key in enumerate(truth["facts"])}
    assert ready.scored(truth, given) == []
    subject = next(one for one in truth["questions"] if one.get("by") == "subject")
    [lost] = subject["items"][0]["facts"]
    assert ready.scored(truth, given | {lost: set()}) == [subject["id"]]


def test_a_scorer_that_is_wrong_is_found_on_the_questions_it_is_wrong_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _, truth = built(**DESIGN["corpora"]["dev"])
    given = {key: {f"chunk:{n}", "document:0"} for n, key in enumerate(truth["facts"])}
    compared = {one["id"] for one in truth["questions"] if one["family"] == "comparison"}
    every = {one["id"] for one in truth["questions"]}
    for spoilt, wrong in (
        ({"recall": [1, 1], "cited": True}, every),  # an empty answer has all
        ({"support": [0, 1]}, every),
        ({"told": None}, compared),
    ):
        monkeypatch.setattr(ready, "score", lambda *of, spoilt=spoilt: score(*of) | spoilt)
        assert set(ready.scored(truth, given)) == wrong


@pytest.mark.parametrize(
    ("truth", "values"),
    [({}, DESIGN["analytics"]), ({"papers": {}}, DESIGN["analytics"] | DESIGN["places"]["analytics"])],
)
def test_a_document_goes_in_with_its_day_and_kind_and_the_map_is_waited_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, truth: dict[str, Any], values: dict[str, Any]
) -> None:
    lines = [
        {"external_id": f"d{n}", "title": f"T{n}", "text": f"Text {n}", "metadata": {"kind": "letter"}} for n in (1, 2)
    ]
    (tmp_path / "documents.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    (tmp_path / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    asked, waited = list[tuple[str, str, bytes]](), list[float]()

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/v1/corpora/c")
        asked.append((request.method, path, request.content))
        if request.method == "PUT":  # it is there from an earlier run
            return httpx.Response(409 if b"entity_types" in request.content else 200)
        if (request.method, path) == ("GET", ""):
            return httpx.Response(200, json={"title": "C", "profiles": {"growth": "g@1", "analytics": "a@1"}})
        if path == "/v1/profiles":
            return httpx.Response(201, json={"profile_id": "analytics:gate@2"})
        if path == "/batches:seal":
            sealed = sum(one[1] == path for one in asked) == 1
            return httpx.Response(200, json={"batch_seq": 1}) if sealed else httpx.Response(204)
        if path == "/submissions":
            return httpx.Response(201, json={"submission_id": "s"})
        return httpx.Response(201, json={"document_id": f"{len(asked)}", "state": "processed"})

    served = iter([None, {"epoch": 1}])
    monkeypatch.setattr(ready.time, "sleep", waited.append)
    monkeypatch.setattr(ready.waves, "served", lambda api, corpus: next(served))
    with httpx.Client(base_url="http://a", transport=httpx.MockTransport(answer)) as api:
        ready.load(api, "c", tmp_path)
    created, registered, bound, *posted = [one for one in asked if one[0] in ("PUT", "POST")]
    assert [one["label"] for one in json.loads(created[2])["entity_types"]["entities"]] == DESIGN["entity_types"]
    profile = json.loads(registered[2])
    assert (profile["kind"], profile["name"], registered[1]) == ("analytics", "agent-gate", "/v1/profiles")
    [shipped] = json.loads(files("ig_analytics").joinpath("live.json").read_text("utf-8"))
    assert profile["config"] == shipped["config"] | values != shipped["config"]  # finer with places
    assert json.loads(bound[2]) == {"title": "C", "profiles": {"growth": "g@1", "analytics": "analytics:gate@2"}}
    assert [one[1] for one in posted] == ["/submissions"] + ["/documents"] * 2 + ["/batches:seal"] * 2
    assert b'{"kind": "letter"}' in posted[1][2] and b"Text 1" in posted[1][2]
    assert len(waited) == 1  # for the map


def test_a_corpus_of_the_repository_is_loaded_by_its_name(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = list[Any]()
    monkeypatch.setattr(ready, "mapped", lambda *_: None)
    monkeypatch.setattr(ready.httpx.Client, "put", lambda *_, **__: httpx.Response(409))
    monkeypatch.setattr(ready.loader, "load", lambda api, *given: loaded.extend(given))
    monkeypatch.setattr(ready.loader, "jsonl", lambda documents: documents)
    monkeypatch.setattr(ready.waves, "served", lambda *_: {"epoch": 1})
    monkeypatch.setenv("IG_API_URL", "http://a")
    monkeypatch.setenv("IG_API_TOKEN", "t")
    assert ready.main("load", "c", "dev-cases") == 0
    assert loaded == ["c", "c", EVALS / "demos" / "agent-cases-dev" / "documents.jsonl"] and loaded[2].exists()


def test_the_check_reads_the_database_and_keeps_what_gives_each_sentence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    truth = {"names": NAMES, "facts": {"f1": FACTS["f1"]}, "questions": []}

    def documents(*names: str) -> None:
        held = "\n".join(json.dumps({"external_id": name, "text": TEXT}) for name in names)
        (tmp_path / "documents.jsonl").write_text(held, encoding="utf-8")

    documents("one")
    (tmp_path / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    answers: dict[str, Any] = {
        ready.CURRENT: [("one", "d", 1, 0, 42)], ready.LINKED: [(1, "Orvel Works")], ready.DOMAINS: [(4,)],
    }  # fmt: skip

    class Connection:
        def __enter__(self) -> Connection:
            return self

        def __exit__(self, *_: object) -> None: ...

        def execute(self, query: str, _: Any) -> Connection:
            self.rows = answers[query]
            return self

        def fetchall(self) -> Any:
            return self.rows

    monkeypatch.setattr(ready.psycopg, "connect", lambda url: Connection())
    assert ready.check("url", "c", tmp_path, tmp_path / "run")
    assert json.loads((tmp_path / "run" / "where.json").read_text()) == {"f1": ["chunk:1", "document:d"]}
    assert "Orvel" not in capsys.readouterr().out
    earlier = [("one", "d", 1, 0, 42), ("zero", "e", 2, 0, 9)]  # a document of an earlier draw
    for query, rows in ((ready.DOMAINS, [(3,)]), (ready.LINKED, []), (ready.CURRENT, []), (ready.CURRENT, earlier)):
        kept, answers[query] = answers[query], rows
        assert not ready.check("url", "c", tmp_path, tmp_path / "run")
        answers[query] = kept
    monkeypatch.setattr(ready, "scored", lambda *_: ["sweep-1"])
    assert not ready.check("url", "c", tmp_path, tmp_path / "run")
    monkeypatch.setattr(ready, "scored", lambda *_: [])
    documents("one", "two")  # one that did not come through
    assert not ready.check("url", "c", tmp_path, tmp_path / "run")
    documents("one")
    (tmp_path / "truth.json").write_text(
        json.dumps(truth | {"papers": {"glass": ["one"], "clay": ["two"]}}), encoding="utf-8"
    )
    assert ready.check("url", "c", tmp_path, tmp_path / "run")  # a topic is no sentence, and is not counted as one
    truth["facts"]["f2"] = {"document": "one", "start": 36, "end": 42}  # a sentence that states no name
    (tmp_path / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
    assert ready.check("url", "c", tmp_path, tmp_path / "run")
    kept, answers[ready.CURRENT] = answers[ready.CURRENT], [("one", "d", 1, 0, 30)]
    assert not ready.check("url", "c", tmp_path, tmp_path / "run")
    answers[ready.CURRENT] = kept
    for count in ("cyrillic", "apart"):  # the latter decides nothing
        told = {"latin": [4, 4], count: [3, 4]}
        monkeypatch.setattr(ready, "linked", lambda *_, told=told: told)
        assert ready.check("url", "c", tmp_path, tmp_path / "run") == (count == "apart")
