"""Demonstrations (02 §7.7, PL-190): the listing of the deployment's folder, a load by name through the job that loads
titles, on a real PostgreSQL, and the demonstrations of the repository."""

import json
import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from contracts import validate
from fastapi.testclient import TestClient
from ig_common.worker import Task, Worker
from ig_ingestion import api, demonstrations, loader
from ingestiontest import OPERATOR, READER, ROUTED, SPLITTING, STAND_IN, Gateway, page, run
from pgtest import connect, needs_database, role_url
from pipelinetest import bind

ROOT = Path(__file__).resolve().parents[1]
LISTING, LOAD = "/v1/demonstrations", "/v1/corpora/c/submissions:load"
CARD = {"title": "T", "about": "A.", "corpus_id": "demo-c", "documents": 2}
SET = [
    {"external_id": "a", "title": "A", "text": "Text a.", "metadata": {"kind": "note"}},
    {"op": "retire", "external_id": "a"},
    {"external_id": "b", "title": "B", "path": "texts/b.md"},
]


def put(folder: Path, card: dict[str, Any], records: list[dict[str, Any]] | None = None) -> Path:
    """A demonstration's folder: its card and, of a file of records, the file with the text it names."""
    (folder / "texts").mkdir(parents=True)
    (folder / "demo.json").write_text(json.dumps(card), encoding="utf-8")
    if records is not None:
        (folder / "set.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
        (folder / "texts" / "b.md").write_text("Text b.", encoding="utf-8")
    return folder


def link(at: Path, folder: Path) -> None:
    """A link to a folder: on Windows a junction, which every user may make."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(at), str(folder)], check=True, capture_output=True)
    else:
        at.symlink_to(folder, target_is_directory=True)


def deep(levels: int) -> dict[str, Any]:
    nested: dict[str, Any] = {}
    for _ in range(levels):
        nested = {"a": nested}
    return nested


@pytest.fixture
def demos(tmp_path: Path) -> Path:
    put(tmp_path / "demos" / "sound", CARD | {"source": {"type": "jsonl", "path": "set.jsonl"}}, SET)
    return tmp_path / "demos"


@pytest.fixture
def client(url: str, blobs: Path, demos: Path) -> Iterator[TestClient]:
    bind(url, chunking=SPLITTING, embedding=ROUTED)
    app = api.create(
        role_url(url, "ingestion"), blobs, 2**16, {"text/plain", "text/markdown"}, 400, demonstrations=demos
    )
    with TestClient(app, headers=loader.IDENTITY) as client:
        yield client


def job(
    url: str,
    api_: httpx.Client,
    demos: Path,
    blobs: Path,
    asked: list[str] | None = None,
    lost: Path | None = None,
    waited: Callable[[Task], None] = lambda _: None,
) -> tuple[Any, ...]:
    """One run of the load job, the documents' jobs run in its waits: its status, result and error. The file `lost`
    goes once the source has been read; `waited` is called at the end of each wait."""

    def records(name: str) -> list[loader.Record]:
        given = demonstrations.records(demos, name)
        if lost:
            lost.unlink()
        return given

    def article(request: httpx.Request) -> httpx.Response:
        assert asked is not None, "the article source was asked"
        asked.append(title := request.url.params["titles"])
        return page(title, pageid=1, extract=f"Text of {title}.")

    def wait(task: Task, _: float) -> None:
        while run(url, blobs, Gateway()):
            pass
        waited(task)

    with httpx.Client(transport=httpx.MockTransport(article)) as source:
        ready = loader.Listening(api_)
        handler = loader.handler(api_, source, STAND_IN, ready, wait, records)
        with Worker(role_url(url, "ingestion"), "ingestion", {loader.JOB: handler}, validate=validate) as one:
            assert one.run_once()
    with connect(url) as conn:
        query = "SELECT status, result, error->>'message' FROM pipeline.jobs WHERE job_type = %s"
        return conn.execute(query, (loader.JOB,)).fetchone()


def rows(url: str) -> list[tuple[Any, ...]]:
    """The load's rows: title, external id, whether a document is held, why none is."""
    with connect(url) as conn:
        query = "SELECT title, external_id, document_id IS NOT NULL, skipped FROM ingestion.submission_titles"
        return conn.execute(query + " ORDER BY ordinal").fetchall()


def held(url: str) -> list[tuple[Any, ...]]:
    with connect(url) as conn:
        return conn.execute(
            "SELECT d.external_id, d.metadata, d.current_version, v.state FROM ingestion.documents d"
            " JOIN ingestion.document_versions v"
            " ON (v.document_id, v.document_version) = (d.document_id, d.current_version) ORDER BY 1"
        ).fetchall()


def told(root: Path | None) -> dict[str, tuple[str | None, bool]]:
    """Of each listed demonstration, why it cannot be loaded and whether its card was read."""
    return {one.name: (one.unavailable, one.card is not None) for one in demonstrations.listed(root)}


def test_the_listing_gives_each_card_with_what_its_corpus_is_created_with(tmp_path: Path) -> None:
    profile = {"kind": "analytics", "name": "own", "config": {"levels": [1]}}
    card = CARD | {
        "source": {"type": "directory", "path": "texts"},
        "entity_types": "types.json",
        "profiles": [profile],
    }
    folder = put(tmp_path / "one", card)
    (folder / "types.json").write_text('{"entities": [{"label": "person"}]}', encoding="utf-8")
    [one] = demonstrations.listed(tmp_path)
    assert one.model_dump() == {
        "name": "one",
        "unavailable": None,
        "card": CARD
        | {"source": "directory", "entity_types": {"entities": [{"label": "person"}]}, "profiles": [profile]},
    }
    assert demonstrations.listed(None) == demonstrations.listed(tmp_path / "none") == []  # a deployment without them


def test_the_listing_is_by_name_and_reads_a_file_that_begins_with_a_byte_order_mark(tmp_path: Path) -> None:
    for name in ("b", "c", "a"):
        card = put(tmp_path / name, CARD | {"source": {"type": "directory", "path": "texts"}}) / "demo.json"
        card.write_bytes(b"\xef\xbb\xbf" + card.read_bytes())
    assert [(one.name, one.unavailable) for one in demonstrations.listed(tmp_path)] == [
        ("a", None),
        ("b", None),
        ("c", None),
    ]


@pytest.mark.parametrize(
    ("changed", "said", "read"),
    [
        ({"source": {"type": "jsonl", "path": "absent.jsonl"}}, "absent.jsonl is not here", True),
        ({"source": {"type": "jsonl", "path": "texts"}}, "type jsonl", True),
        ({"source": {"type": "directory", "path": "set.jsonl"}}, "type directory", True),
        ({"source": {"type": "jsonl", "path": "../sound/set.jsonl"}}, "outside", True),
        ({"source": {"type": "feed", "path": "x"}}, "source.type", False),
        ({"title": None}, "demo.json: title", False),
        ({"documents": "2"}, "documents", False),
        ({"colour": "red"}, "colour", False),
        ({"entity_types": "../types.json"}, "outside", False),
        ({"entity_types": "absent.json"}, "absent.json", False),
        ({"entity_types": "demo.txt"}, "demo.txt", False),
        ({"profiles": [{"kind": "analytics", "name": "a", "config": {}, "colour": "red"}]}, "colour", False),
        ({"profiles": [{"kind": "analytics", "name": "a", "config": deep(300)}]}, "recursion limit", False),
        ({"profiles": [{"kind": "agent", "name": "a", "config": {}}]}, "the deployment's", False),
        ({"profiles": [{"kind": "summary", "name": "a", "config": {}}]}, "the deployment's", False),
    ],
)
def test_one_that_cannot_be_loaded_says_why_beside_a_sound_one(
    demos: Path, changed: dict[str, Any], said: str, read: bool
) -> None:
    (demos / "types.json").write_text("{}", encoding="utf-8")
    broken = put(demos / "broken", CARD | {"source": {"type": "jsonl", "path": "set.jsonl"}} | changed, SET)
    (broken / "demo.txt").write_text("not JSON", encoding="utf-8")
    listed = told(demos)
    reason, carded = listed["broken"]
    assert reason and said in reason and str(demos) not in reason
    assert (carded, listed["sound"]) == (read, (None, True))
    with pytest.raises((OSError, ValueError)):  # and it is not loaded either
        demonstrations.declared(demos, "broken")


@pytest.mark.parametrize("types", ['{"a": "\\ud800"}', '{"a": ' * 300 + "1" + "}" * 300, "[1]"])
def test_entity_types_that_no_answer_can_hold_leave_the_others_listed(demos: Path, blobs: Path, types: str) -> None:
    card = CARD | {"source": {"type": "jsonl", "path": "set.jsonl"}, "entity_types": "types.json"}
    (put(demos / "broken", card, SET) / "types.json").write_text(types, encoding="utf-8")
    app = api.create("postgresql://nowhere", blobs, 1, set(), 1, demonstrations=demos)
    answer = TestClient(app, headers=READER).get(LISTING)
    assert answer.status_code == 200, answer.text
    broken, sound = answer.json()["items"]
    assert broken["unavailable"].startswith("types.json: ") and sound["unavailable"] is None


def test_a_folder_without_a_card_or_of_another_name_or_that_leaves_the_folder(demos: Path, tmp_path: Path) -> None:
    (demos / "bare").mkdir()
    (demos / "Not A Name").mkdir()
    (demos / "file").write_text("x", encoding="utf-8")
    (demos / "garbled").mkdir()
    (demos / "garbled" / "demo.json").write_bytes(b"\xff{")
    outside = put(tmp_path / "outside", CARD | {"source": {"type": "articles", "path": "titles.txt"}})
    (outside / "titles.txt").write_text("A line of a file outside", encoding="utf-8")
    link(demos / "linked", outside)
    listed = told(demos)
    assert listed.keys() == {"bare", "garbled", "linked", "sound"} and "demo.json" in (listed["bare"][0] or "")
    assert [name for name, (reason, _) in listed.items() if reason is None] == ["sound"]
    for read in (demonstrations.declared, demonstrations.records):
        with pytest.raises(ValueError, match="linked is outside its folder"):
            read(demos, "linked")


def test_a_folder_of_texts_is_a_source_and_a_link_out_of_it_is_refused(tmp_path: Path) -> None:
    folder = put(tmp_path / "demos" / "one", CARD | {"source": {"type": "directory", "path": "texts"}})
    (folder / "texts" / "a.txt").write_text("Text a.", encoding="utf-8")
    [one] = demonstrations.records(tmp_path / "demos", "one")
    assert (one.external_id, one.title) == ("a.txt", "a")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "b.txt").write_text("Not of it.", encoding="utf-8")
    try:
        os.symlink(tmp_path / "outside" / "b.txt", folder / "texts" / "b.txt")
    except OSError:  # a host whose user may not link a file: the folder's junction, which its walk goes through
        link(folder / "texts" / "linked", tmp_path / "outside")
    with pytest.raises(ValueError, match="outside"):
        demonstrations.records(tmp_path / "demos", "one")


@needs_database
def test_a_reader_lists_the_demonstrations_and_only_an_operator_loads_one(client: TestClient) -> None:
    listed = client.get(LISTING, headers=READER)
    assert listed.status_code == 200, listed.text
    [one] = listed.json()["items"]
    assert (one["name"], one["unavailable"], one["card"]["source"]) == ("sound", None, "jsonl")
    body = {"label": "l", "demonstration": "sound"}
    assert client.post(LOAD, json=body, headers=READER).status_code == 403
    assert client.get(LISTING, headers={"X-User-Id": "", "X-User-Roles": ""}).status_code == 401


@needs_database
def test_a_load_takes_titles_or_a_demonstration_of_the_deployment(client: TestClient, demos: Path) -> None:
    put(demos / "absent", CARD | {"source": {"type": "jsonl", "path": "absent.jsonl"}})
    put(demos / "wrong", CARD | {"source": {"type": "jsonl", "path": "set.jsonl"}}, [{"external_id": "a"}])
    for name, titles in (("long", "t" * 1001), ("zero", "t\x00"), ("none", "\n")):
        folder = put(demos / name, CARD | {"source": {"type": "articles", "path": "titles.txt"}})
        (folder / "titles.txt").write_text(titles, encoding="utf-8")
    put(demos / "id", CARD | {"source": {"type": "jsonl", "path": "set.jsonl"}}, [SET[0] | {"external_id": "a" * 257}])
    for body, status, code in (
        ({}, 400, "invalid_request"),
        ({"titles": ["t"], "demonstration": "sound"}, 400, "invalid_request"),
        ({"demonstration": "../demos/sound"}, 400, "invalid_request"),
        ({"demonstration": "other"}, 404, "not_found"),
        ({"demonstration": "absent"}, 409, "conflict"),
        ({"demonstration": "long"}, 409, "conflict"),
        ({"demonstration": "zero"}, 409, "conflict"),
        ({"demonstration": "none"}, 409, "conflict"),
        ({"demonstration": "id"}, 409, "conflict"),
        ({"demonstration": "wrong"}, 409, "conflict"),
    ):
        answer = client.post(LOAD, json={"label": "l"} | body, headers=OPERATOR)
        assert (answer.status_code, answer.json()["error"]["code"]) == (status, code), (body, answer.text)
    assert "line 1" in answer.json()["error"]["message"]  # what is wrong with it
    assert client.get("/v1/corpora/c/submissions").json()["items"] == []  # nothing was opened


@needs_database
def test_a_load_by_name_registers_what_its_source_declares_and_ends_with_what_it_retires(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    answer = client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR)
    assert answer.status_code == 202, answer.text
    with connect(url) as conn:
        [(given, declared)] = conn.execute(
            "SELECT j.input, s.declared_documents FROM pipeline.jobs j JOIN ingestion.submissions s USING (job_id)"
        ).fetchall()
    assert given == {"submission_id": answer.json()["submission_id"], "demonstration": "sound"} and declared == 2
    assert rows(url) == [("A", "a", False, None), ("B", "b", False, None)]
    status, result, _ = job(url, client, demos, blobs)
    assert (status, result) == ("succeeded", {"documents": 2, "skipped": 0, "batches": [1, 2]})
    assert held(url) == [("a", {"kind": "note"}, 1, "deleted"), ("b", {}, 1, "ready")]
    with connect(url) as conn:
        batches = conn.execute("SELECT documents, chunks_retired FROM ingestion.batches ORDER BY batch_seq").fetchall()
    assert batches == [(2, 0), (0, 1)]  # the retirement is a batch of its own, after the documents


@needs_database
def test_a_load_by_name_goes_on_where_it_stopped_and_skips_what_its_source_lost(
    client: TestClient, url: str, blobs: Path, demos: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    register: Callable[..., Any] = loader._register

    def once(api_: httpx.Client, corpus: str, submission: str, document: loader.Document, chain: Any) -> Any:
        if document.external_id == "b":
            raise RuntimeError("the process stops")
        return register(api_, corpus, submission, document, chain)

    monkeypatch.setattr(loader, "_register", once)
    assert job(url, client, demos, blobs)[0] == "queued"  # its attempt failed; it waits for the next
    assert [row[2] for row in rows(url)] == [True, False]
    monkeypatch.setattr(loader, "_register", register)
    records = [SET[0] | {"text": "Another text a."}, SET[1]]  # changed meanwhile: `a` is not read again, `b` is gone
    (demos / "sound" / "set.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    with connect(url) as conn:
        conn.execute("UPDATE pipeline.jobs SET available_at = now()")
    status, result, _ = job(url, client, demos, blobs)
    assert (status, result["documents"], result["skipped"]) == ("succeeded", 1, 1)
    assert [(row[1], row[2]) for row in rows(url)] == [("a", True), ("b", False)] and "no longer" in rows(url)[1][3]
    assert held(url) == [("a", {"kind": "note"}, 1, "deleted")]


@needs_database
def test_a_load_whose_demonstration_has_gone_or_retires_what_was_never_held_fails_for_good(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    source = demos / "sound" / "set.jsonl"
    whole = source.read_text(encoding="utf-8")
    source.unlink()
    status, _, said = job(url, client, demos, blobs)
    assert status == "dead" and "sound" in said
    source.write_text(whole + '\n{"op": "retire", "external_id": "z"}', encoding="utf-8")
    with connect(url) as conn:
        [(job_id,)] = conn.execute("SELECT job_id FROM pipeline.jobs WHERE job_type = %s", (loader.JOB,)).fetchall()
        conn.execute("SELECT pipeline.retry_job(%s)", (job_id,))
    status, _, said = job(url, client, demos, blobs)
    assert status == "dead" and "'z'" in said
    assert held(url)[0][3] == "ready"  # nothing was deleted


@needs_database
def test_a_text_under_a_new_id_outlives_the_old_one_and_a_file_that_goes_during_the_load_is_skipped(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    records = [SET[0], {"external_id": "new", "title": "N", "text": SET[0]["text"]}, SET[1], SET[2]]
    (demos / "sound" / "set.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    status, result, _ = job(url, client, demos, blobs, lost=demos / "sound" / "texts" / "b.md")
    assert (status, result) == ("succeeded", {"documents": 2, "skipped": 1, "batches": [1, 2]})
    assert [(name, version, state) for name, _, version, state in held(url)] == [
        ("a", 1, "deleted"),
        ("new", 2, "ready"),  # a duplicate of `a` until `a` went
    ]
    said = rows(url)[2][3]
    assert said is not None and "b.md" in said and str(demos) not in said


@needs_database
def test_a_document_that_is_refused_and_retired_too_is_skipped_and_the_load_ends(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    records = [SET[0] | {"text": ""}, SET[1], SET[2]]
    (demos / "sound" / "set.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    status, result, _ = job(url, client, demos, blobs)
    assert (status, result) == ("succeeded", {"documents": 1, "skipped": 1, "batches": [1]})
    assert "empty" in rows(url)[0][3] and [one[0] for one in held(url)] == ["b"]


@needs_database
def test_a_load_that_was_cancelled_during_its_last_wait_deletes_nothing(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    job(url, client, demos, blobs, waited=lambda task: task.lost.set())
    assert [one[3] for one in held(url)] == ["ready", "ready"]


@needs_database
@pytest.mark.parametrize("stop", ["the copy", "the last seal", "the listener"])
def test_a_load_that_stops_after_its_deletions_goes_on_from_there(
    client: TestClient, url: str, blobs: Path, demos: Path, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    """`new` holds the text of `a`, which goes: its registration again and the last seal are what a stop may miss."""
    records = [SET[0], {"external_id": "new", "title": "N", "text": SET[0]["text"]}, SET[1], SET[2]]
    (demos / "sound" / "set.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    assert client.post(LOAD, json={"label": "l", "demonstration": "sound"}, headers=OPERATOR).status_code == 202
    call: Callable[..., Any] = loader._call
    seen: list[str] = []

    def stopped(api_: httpx.Client, method: str, path: str, **request: Any) -> Any:
        if "DELETE" in seen and (
            (stop == "the copy" and path.endswith("/documents")) or (stop == "the last seal" and path.endswith(":seal"))
        ):
            raise RuntimeError("the process stops")
        if stop == "the listener" and method == "DELETE":
            raise httpx.ConnectError("no listener")
        seen.append(method)
        return call(api_, method, path, **request)

    monkeypatch.setattr(loader, "_call", stopped)
    assert job(url, client, demos, blobs)[0] == "queued"
    with connect(url) as conn:
        [(attempts,)] = conn.execute("SELECT attempt FROM pipeline.jobs WHERE job_type = %s", (loader.JOB,)).fetchall()
        assert attempts == (0 if stop == "the listener" else 1)  # a listener that is gone costs no attempt
        conn.execute("UPDATE pipeline.jobs SET available_at = now()")
    monkeypatch.setattr(loader, "_call", call)
    status, result, _ = job(url, client, demos, blobs)
    assert (status, result["documents"], result["skipped"]) == ("succeeded", 3, 0)
    assert {name: state for name, _, _, state in held(url)} == {"a": "deleted", "b": "ready", "new": "ready"}
    with connect(url) as conn:
        [(pending,)] = conn.execute(
            "SELECT count(*) FROM ingestion.document_versions WHERE state = 'ready' AND sealed_batch_seq IS NULL"
        ).fetchall()
        [(retired,)] = conn.execute("SELECT sum(chunks_retired) FROM ingestion.batches").fetchall()
    assert (pending, retired) == (0, 1)


@needs_database
def test_a_live_demonstration_loads_its_titles_from_the_article_source(
    client: TestClient, url: str, blobs: Path, demos: Path
) -> None:
    live = put(demos / "live", CARD | {"source": {"type": "articles", "path": "titles.txt"}})
    (live / "titles.txt").write_text("Alpha\n\n Beta \n", encoding="utf-8")
    assert client.post(LOAD, json={"label": "l", "demonstration": "live"}, headers=OPERATOR).status_code == 202
    assert rows(url) == [("Alpha", None, False, None), ("Beta", None, False, None)]
    asked: list[str] = []
    assert job(url, client, demos, blobs, asked)[0] == "succeeded"
    assert asked == ["Alpha", "Beta"] and [one[0] for one in held(url)] == ["Alpha", "Beta"]


def test_the_repository_s_demonstrations_are_sound_and_the_live_one_opens_with_the_reference_titles() -> None:
    listed = {one.name: one for one in demonstrations.listed(ROOT / "evals" / "demos")}
    live = listed["wiki-150"]
    assert live.card is not None and (live.unavailable, live.card.source) == (None, "articles")
    assert "network" in live.card.about
    titles = demonstrations.declared(ROOT / "evals" / "demos", "wiki-150")
    assert len(titles) == live.card.documents == 150
    assert len(set(titles)) == 150
    reference = loader.titles(ROOT / "fixtures" / "reference" / "titles.txt")
    assert len(reference) == 40 and [title for _, title in titles[:40]] == reference
