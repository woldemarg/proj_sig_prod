"""The datasets on disk: what a dataset takes, and when."""

import io
import uuid
from pathlib import Path

import pytest

from ig_datasets.store import Dataset, Datasets, Refused, UnknownDataset


def draft(root: Path, *names: str) -> tuple[Datasets, uuid.UUID]:
    datasets = Datasets(root)
    dataset_id = uuid.UUID(datasets.create("Field notes").id)
    for name in names:
        datasets.add(dataset_id, name, io.BytesIO(name.encode()))
    return datasets, dataset_id


def states(dataset: Dataset) -> dict[str, str]:
    return {file.name: file.state for file in dataset.files}


def test_a_dataset_is_read_back_as_it_was_written(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "a.pdf", "b.docx")
    dataset = Datasets(tmp_path).get(dataset_id)  # another reader of the same root, as after a restart
    assert (dataset.title, dataset.state) == ("Field notes", "draft")
    assert [(file.name, file.size) for file in dataset.files] == [("a.pdf", 5), ("b.docx", 6)]
    assert (datasets.folder(dataset_id) / "source" / "a.pdf").read_bytes() == b"a.pdf"
    assert datasets.every() == [dataset]


def test_an_unknown_dataset_is_named_as_such(tmp_path: Path) -> None:
    with pytest.raises(UnknownDataset):
        Datasets(tmp_path).get(uuid.uuid4())


def test_a_dataset_takes_no_file_once_its_processing_started(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "a.txt")
    assert datasets.start(dataset_id).state == "processing"
    with pytest.raises(Refused, match="no more files"):
        datasets.add(dataset_id, "b.txt", io.BytesIO(b"b"))
    datasets.settle(dataset_id, "a.txt", "ready")
    assert datasets.get(dataset_id).state == "processed"
    with pytest.raises(Refused, match="no more files"):
        datasets.add(dataset_id, "b.txt", io.BytesIO(b"b"))
    assert [path.name for path in (datasets.folder(dataset_id) / "source").iterdir()] == ["a.txt"]


def test_a_name_is_taken_once_however_its_accents_are_written(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "café.txt")
    with pytest.raises(Refused, match="already holds"):
        datasets.add(dataset_id, "café.txt", io.BytesIO(b"another"))


@pytest.mark.parametrize("name", ["", ".", "..", "../a.txt", "a/b.txt", "a\\b.txt", ".hidden", "a\n.txt", "я" * 121])
def test_a_name_that_could_leave_the_folder_or_not_fit_is_refused(tmp_path: Path, name: str) -> None:
    datasets, dataset_id = draft(tmp_path)
    with pytest.raises(Refused):
        datasets.add(dataset_id, name, io.BytesIO(b"a"))
    assert list((datasets.folder(dataset_id) / "source").iterdir()) == []


def test_processing_again_takes_only_the_files_that_failed(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "a.pdf", "b.pdf", "c.pdf")
    datasets.start(dataset_id)
    with pytest.raises(Refused, match="no file to process"):
        datasets.start(dataset_id)
    for name, state in (("a.pdf", "ready"), ("b.pdf", "failed"), ("c.pdf", "review_required")):
        datasets.settle(dataset_id, name, state, "why")  # type: ignore[arg-type]
    again = datasets.start(dataset_id)
    assert states(again) == {"a.pdf": "ready", "b.pdf": "queued", "c.pdf": "review_required"}
    assert [file.reason for file in again.files] == ["why", None, "why"]


def test_a_dataset_goes_to_one_corpus(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "a.txt", "b.pdf")
    with pytest.raises(Refused, match="not processed"):
        datasets.build(dataset_id, "field-notes")
    datasets.start(dataset_id)
    datasets.settle(dataset_id, "a.txt", "ready")
    datasets.settle(dataset_id, "b.pdf", "failed", "damaged")
    assert datasets.unsent() is None
    queued = datasets.build(dataset_id, "field-notes")
    assert datasets.unsent() == queued == datasets.get(dataset_id)
    for change in (lambda: datasets.build(dataset_id, "field-notes"), lambda: datasets.start(dataset_id)):
        with pytest.raises(Refused, match="being sent"):
            change()
    datasets.settle_build(dataset_id, "failed", "no such corpus")
    datasets.build(dataset_id, "notes")  # another one, since the first took nothing
    datasets.settle_build(dataset_id, "sent")
    with pytest.raises(Refused, match="belongs to the corpus notes"):
        datasets.build(dataset_id, "field-notes")
    datasets.start(dataset_id)  # the file that failed, again
    datasets.settle(dataset_id, "b.pdf", "ready")
    datasets.build(dataset_id, "notes")  # and then sent after the others


def test_a_dataset_without_a_text_is_not_built(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path, "a.pdf")
    datasets.start(dataset_id)
    datasets.settle(dataset_id, "a.pdf", "failed", "damaged")
    with pytest.raises(Refused, match="none of its files"):
        datasets.build(dataset_id, "field-notes")


def test_an_empty_dataset_is_not_processed(tmp_path: Path) -> None:
    datasets, dataset_id = draft(tmp_path)
    with pytest.raises(Refused, match="no file to process"):
        datasets.start(dataset_id)
