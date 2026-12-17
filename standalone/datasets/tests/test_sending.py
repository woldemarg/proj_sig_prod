"""A dataset sent to a corpus: what the stack is asked for, and what its answers make of the build."""

import io
import json
import re
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from ig_datasets import sending, worker
from ig_datasets.store import Build, Datasets


class Stack:
    """The ingestion API of the corpus `notes`, as far as a build asks it. A document is processed after one read;
    one whose text is in `refused` is answered with that status, one in `broken` fails its processing."""

    def __init__(self, refused: dict[str, int] | None = None, broken: set[str] | None = None) -> None:
        self.refused, self.broken = refused or {}, broken or set()
        self.documents: dict[str, dict[str, Any]] = {}  # by external id
        self.keys: list[str] = []
        self.pending, self.sealed, self.down = False, 0, False
        self.client = httpx.Client(transport=httpx.MockTransport(self.answer), base_url="http://stack")

    def answer(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("refused")
        path = request.url.path
        if not path.startswith("/v1/corpora/notes/"):
            return self.error(404, "no corpus or alias")
        match request.method, path.removeprefix("/v1/corpora/notes/"):
            case "GET", "documents":
                return httpx.Response(200, json={"items": list(self.documents.values())})
            case "POST", "submissions":
                self.keys.append(request.headers["Idempotency-Key"])
                return httpx.Response(201, json={"submission_id": "s"})
            case "POST", "documents":
                return self.register(request.read().decode())
            case "POST", "batches:seal":
                sealed, self.pending = self.pending, False
                self.sealed += sealed
                return httpx.Response(200, json={"batch_seq": self.sealed}) if sealed else httpx.Response(204)
            case _:
                [document] = [d for d in self.documents.values() if d["document_id"] == path.rsplit("/", 1)[1]]
                shown = dict(document)
                if document["state"] == "registered":
                    document["state"] = "failed" if document["text"] in self.broken else "ready"
                return httpx.Response(200, json=shown)

    def register(self, body: str) -> httpx.Response:
        fields = dict(re.findall(r'name="(\w+)"\r\n\r\n(.*?)\r\n--', body, re.S))
        [text] = re.findall(r'name="file".*?\r\n\r\n(.*?)\r\n--', body, re.S)
        if text in self.refused:
            return self.error(self.refused[text], "the file is larger than the limit")
        name = fields["external_id"]
        if name not in self.documents:
            twin = any(document["text"] == text for document in self.documents.values())
            self.pending |= not twin
            self.documents[name] = fields | {
                "document_id": str(uuid.uuid4()),
                "metadata": json.loads(fields["metadata"]),
                "text": text,
                "state": "duplicate" if twin else "registered",
                "versions": [{"error": {"message": "the model was away"}}],
            }
        return httpx.Response(202, json=self.documents[name])

    @staticmethod
    def error(status: int, message: str) -> httpx.Response:
        return httpx.Response(status, json={"error": {"code": "x", "message": message}})


def processed(root: Path, corpus: str = "notes", **files: str) -> tuple[Datasets, uuid.UUID]:
    """A dataset of text files, whose names have `_` for the dot, processed and queued for `corpus`."""
    datasets = Datasets(root)
    dataset_id = uuid.UUID(datasets.create("Field notes").id)
    for name, text in files.items():
        datasets.add(dataset_id, name.replace("_", "."), io.BytesIO(text.encode()))
    datasets.start(dataset_id)
    while worker.step(datasets):
        pass
    datasets.build(dataset_id, corpus)
    return datasets, dataset_id


def sent(datasets: Datasets, dataset_id: uuid.UUID, stack: Stack) -> Build | None:
    assert sending.step(datasets, stack.client, lambda seconds: None)
    return datasets.get(dataset_id).build


def test_the_texts_become_documents_named_as_the_files(tmp_path: Path) -> None:
    datasets, dataset_id = processed(tmp_path, a_txt="one", b_md="two", c_txt=" ")  # the last one holds no text
    stack = Stack()
    assert sent(datasets, dataset_id, stack) == Build("notes", "sent")
    documents = [(d["external_id"], d["title"], d["media_type"], d["text"]) for d in stack.documents.values()]
    assert documents == [("a.txt", "a", "text/plain", "one"), ("b.md", "b", "text/markdown", "two")]
    assert (stack.sealed, stack.pending) == (1, False)
    assert not sending.step(datasets, stack.client)  # nothing waits


def test_a_build_repeated_after_a_stop_adds_nothing_twice(tmp_path: Path) -> None:
    datasets, dataset_id = processed(tmp_path, a_txt="one", b_txt="two")
    stack = Stack()
    sent(datasets, dataset_id, stack)
    datasets.settle_build(dataset_id, "sending")  # the service stopped before it wrote the outcome
    assert sent(Datasets(tmp_path), dataset_id, stack) == Build("notes", "sent")
    assert (len(stack.documents), stack.sealed, len(set(stack.keys))) == (2, 1, 1)


def test_one_document_the_corpus_does_not_take_is_named(tmp_path: Path) -> None:
    datasets, dataset_id = processed(tmp_path, a_txt="one", b_txt="two", c_txt="three", d_txt="one")
    build = sent(datasets, dataset_id, Stack(refused={"two": 413}, broken={"three"}))
    assert build is not None and build.state == "sent"
    assert str(build.reason).split("; ") == [
        "b.txt: the file is larger than the limit (413)",
        "d.txt: the corpus holds the same text already",
        "c.txt: the model was away",
    ]


@pytest.mark.parametrize(
    ("corpus", "refused", "down", "reason"),
    [
        ("elsewhere", {}, False, "no corpus or alias (404)"),
        ("notes", {"one": 403}, False, "the file is larger than the limit (403)"),
        ("notes", {"one": 413}, False, "the corpus took no file"),
        ("notes", {}, True, "the stack does not answer (ConnectError)"),
    ],
)
def test_a_build_that_fails_says_why_and_can_be_asked_for_again(
    tmp_path: Path, corpus: str, refused: dict[str, int], down: bool, reason: str
) -> None:
    datasets, dataset_id = processed(tmp_path, corpus, a_txt="one")
    stack = Stack(refused)
    stack.down = down
    build = sent(datasets, dataset_id, stack)
    assert build is not None and build.state == "failed" and str(build.reason).startswith(reason)
    datasets.build(dataset_id, "notes")
    assert sent(datasets, dataset_id, Stack()) == Build("notes", "sent")


def test_a_corpus_with_other_documents_is_left_alone(tmp_path: Path) -> None:
    datasets, dataset_id = processed(tmp_path, a_txt="one")
    stack = Stack()
    stack.documents["a.txt"] = {"document_id": "x", "metadata": {}, "text": "other", "state": "ready"}
    build = sent(datasets, dataset_id, stack)
    assert build is not None and build.state == "failed" and "other documents" in str(build.reason)
    assert stack.documents["a.txt"]["text"] == "other"
