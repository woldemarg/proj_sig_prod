"""The queue and the parsing of its files; the parser is the real library, on files that need no model."""

import functools
import io
import multiprocessing
import os
import time
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from docx import Document

from ig_datasets import parsing, worker
from ig_datasets.parsing import Outcome
from ig_datasets.store import Dataset, Datasets


def queued(root: Path, **files: bytes) -> tuple[Datasets, uuid.UUID]:
    """A dataset of `files`, whose names have `_` for the dot, waiting for the worker."""
    datasets = Datasets(root)
    dataset_id = uuid.UUID(datasets.create("Field notes").id)
    for name, data in files.items():
        datasets.add(dataset_id, name.replace("_", "."), io.BytesIO(data))
    datasets.start(dataset_id)
    return datasets, dataset_id


def drained(datasets: Datasets, dataset_id: uuid.UUID, parse: parsing.Parse = parsing.parse) -> Dataset:
    while worker.step(datasets, parse):
        pass
    return datasets.get(dataset_id)


def document(sentences: int) -> bytes:
    made, data = Document(), io.BytesIO()
    made.add_heading("Northport", level=1)
    made.add_paragraph("Twelve units arrived at the port in March. " * sentences)
    made.save(data)
    return data.getvalue()


def test_one_bad_file_does_not_stop_the_others(tmp_path: Path) -> None:
    files = {"a_pdf": b"%PDF-1.7 cut short", "b_csv": b"x,y\n1,2\n", "c_docx": document(sentences=10)}
    datasets, dataset_id = queued(tmp_path, **files, d_txt="Нотатки".encode())
    dataset = drained(datasets, dataset_id)
    assert dataset.state == "processed"
    assert [file.state for file in dataset.files] == ["failed", "failed", "ready", "ready"]
    damaged, unknown, *_ = dataset.files
    assert "damaged PDF" in str(damaged.reason) and "not a PDF" in str(unknown.reason)
    text = parsing.text_path(datasets.folder(dataset_id), "c.docx").read_text(encoding="utf-8")
    assert "Northport" in text and "Twelve units arrived" in text


def test_a_document_the_parser_holds_back_is_a_failed_file(tmp_path: Path) -> None:
    datasets, dataset_id = queued(tmp_path, a_docx=document(sentences=0))
    [file] = drained(datasets, dataset_id).files
    assert file.state == "failed" and "blank" in str(file.reason)


def test_a_text_file_is_its_own_text_if_it_can_be_read(tmp_path: Path) -> None:
    files = {"a_md": b"# Title", "b_txt": "ї".encode("cp1251"), "c_txt": b" \n", "d_txt": b"a\x00b"}
    datasets, dataset_id = queued(tmp_path, **files)
    dataset = drained(datasets, dataset_id)
    assert [file.state for file in dataset.files] == ["ready", "failed", "failed", "failed"]
    assert dataset.files[1].reason == "the file is not UTF-8 text"


def test_a_restart_goes_on_with_the_interrupted_file(tmp_path: Path) -> None:
    datasets, dataset_id = queued(tmp_path, a_txt=b"a", b_txt=b"b", c_txt=b"c")
    worker.step(datasets)
    datasets.settle(dataset_id, "b.txt", "processing")  # the service stopped here
    asked = []

    def parse(folder: Path, name: str) -> Outcome:
        asked.append(name)
        return Outcome("ready")

    assert drained(Datasets(tmp_path), dataset_id, parse).state == "processed"
    assert asked == ["b.txt", "c.txt"]


def test_an_error_of_the_parser_is_the_files_own(tmp_path: Path) -> None:
    datasets, dataset_id = queued(tmp_path, a_pdf=b"a", b_pdf=b"b")

    def parse(folder: Path, name: str) -> Outcome:
        if name == "a.pdf":
            raise OSError("no space left")
        return Outcome("review_required", "a table lost its cells")

    dataset = drained(datasets, dataset_id, parse)
    assert [(file.state, file.reason) for file in dataset.files] == [
        ("failed", "OSError: no space left"),
        ("review_required", "a table lost its cells"),
    ]


def killed(folder: Path, name: str) -> Outcome:
    os._exit(9)


def test_a_parser_that_dies_fails_its_file(tmp_path: Path) -> None:
    outcome = parsing.isolated(killed, tmp_path, "a.pdf")
    assert outcome.state == "failed" and "code 9" in str(outcome.reason)


def endless(folder: Path, name: str) -> Outcome:
    (folder / "part").write_text(str(os.getpid()))
    (folder / "part").replace(folder / "pid")
    time.sleep(60)
    return Outcome("ready")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def within(seconds: float, met: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + seconds
    while not met() and time.monotonic() < deadline:
        time.sleep(0.05)
    return met()


def test_a_parser_ends_with_a_service_that_is_killed(tmp_path: Path) -> None:
    service = multiprocessing.get_context("spawn").Process(target=parsing.isolated, args=(endless, tmp_path, "a.pdf"))
    service.start()
    assert within(20, (tmp_path / "pid").exists)
    parser = int((tmp_path / "pid").read_text())
    assert alive(parser)
    service.kill()
    service.join()
    assert within(10, lambda: not alive(parser))


@pytest.mark.parametrize(
    ("vlm", "reason"),
    [
        (parsing.Vlm("any-model", "http://127.0.0.1:9"), "Ollama"),  # no server there
        (parsing.Vlm("any-model", "not an address"), "base_url"),
    ],
)
def test_a_vision_model_reaches_the_parser_and_a_server_it_cannot_use_fails_the_file(
    tmp_path: Path, vlm: parsing.Vlm, reason: str
) -> None:
    datasets, dataset_id = queued(tmp_path, a_docx=document(sentences=10), b_txt=b"a text of its own")
    parse = functools.partial(parsing.parse, vlm=vlm)
    first, second = drained(datasets, dataset_id, parse).files
    assert first.state == "failed" and reason in str(first.reason)
    assert second.state == "ready"  # a text file needs no model


def test_a_document_is_read_as_before_without_a_vision_model(tmp_path: Path) -> None:
    datasets, dataset_id = queued(tmp_path, a_docx=document(sentences=10))
    [file] = drained(datasets, dataset_id, functools.partial(parsing.parse, vlm=None)).files
    assert file.state == "ready"
