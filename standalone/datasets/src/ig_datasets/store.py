"""The datasets on disk, a folder each under one root; nothing about them is kept anywhere else.

    <root>/<dataset id>/
      dataset.json                     the title, the files and the state of each, and the corpus they went to
      source/<file>                    the files as uploaded
      bundles/<dataset id>/<file>/     what the parser wrote; its `doc.md` is the file's text

A dataset takes files until its processing starts, and none after. Its state is its files' states, so the two cannot
disagree. One process writes a root: its threads share a lock, and `dataset.json` is replaced whole, so a reader needs
none.
"""

import dataclasses
import datetime as dt
import json
import shutil
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import BinaryIO, Literal

FileState = Literal["added", "queued", "processing", "ready", "review_required", "failed"]
DatasetState = Literal["draft", "processing", "processed"]
BuildState = Literal["queued", "sending", "sent", "failed"]
PENDING: set[FileState] = {"queued", "processing"}  # `processing` outside the worker: a run that was interrupted
UNSENT: set[BuildState] = {"queued", "sending"}  # the same for `sending`
USABLE: set[FileState] = {"ready", "review_required"}  # the files whose text a corpus takes
NAME_BYTES = 240  # a file system's 255, less room for the suffix of a file being written
RECORD = "dataset.json"


class UnknownDataset(LookupError):
    """No dataset has this id."""


class Refused(ValueError):
    """The dataset does not take this change; the message says why."""


class BadName(Refused):
    """No file can have this name."""


@dataclasses.dataclass
class File:
    name: str
    size: int
    state: FileState = "added"
    reason: str | None = None  # why it failed, or what a reader should check


@dataclasses.dataclass
class Build:
    """The dataset's files sent to a corpus, whose graph the stack then builds by itself."""

    corpus_id: str
    state: BuildState = "queued"
    reason: str | None = None  # why it failed, or which files the corpus did not take


@dataclasses.dataclass
class Dataset:
    id: str
    title: str
    created_at: str
    files: list[File]
    build: Build | None = None

    @property
    def state(self) -> DatasetState:
        states = {file.state for file in self.files}
        if states & PENDING:
            return "processing"
        return "draft" if states <= {"added"} else "processed"

    def file(self, name: str) -> File | None:
        return next((file for file in self.files if file.name == name), None)


class Datasets:
    """The datasets under `root`."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.Lock()

    def folder(self, dataset_id: uuid.UUID) -> Path:
        return self.root / str(dataset_id)

    def create(self, title: str) -> Dataset:
        dataset_id = uuid.uuid4()
        dataset = Dataset(str(dataset_id), title, dt.datetime.now(dt.UTC).isoformat(), [])
        (self.folder(dataset_id) / "source").mkdir(parents=True)
        self._save(dataset)
        return dataset

    def get(self, dataset_id: uuid.UUID) -> Dataset:
        try:
            record = json.loads((self.folder(dataset_id) / RECORD).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise UnknownDataset(str(dataset_id)) from None
        build = Build(**record["build"]) if record.get("build") else None
        return Dataset(**record | {"files": [File(**file) for file in record["files"]], "build": build})

    def every(self) -> list[Dataset]:
        """Every dataset, the oldest first."""
        found = [self.get(uuid.UUID(record.parent.name)) for record in self.root.glob(f"*/{RECORD}")]
        return sorted(found, key=lambda dataset: (dataset.created_at, dataset.id))

    def add(self, dataset_id: uuid.UUID, name: str, data: BinaryIO) -> File:
        """The file `name` with the bytes of `data`, added to a dataset not processed yet."""
        name = unicodedata.normalize("NFC", name)  # some systems send a name's accents apart; the parser joins them
        _check_name(name)
        self._open(dataset_id, name)  # refused before the bytes are read
        source = self.folder(dataset_id) / "source"
        part = source / f".{uuid.uuid4()}"  # no file's name starts with a dot
        try:
            with part.open("wb") as file:
                shutil.copyfileobj(data, file)
            with self.lock:
                dataset = self._open(dataset_id, name)  # again: the lock was free while the bytes were read
                added = File(name, part.stat().st_size)
                dataset.files.append(added)
                part.replace(source / name)
                self._save(dataset)
        finally:
            part.unlink(missing_ok=True)
        return added

    def start(self, dataset_id: uuid.UUID) -> Dataset:
        """The dataset's files queued: every one of a draft, and, once it is processed, those that failed."""
        with self.lock:
            dataset = self.get(dataset_id)
            waiting = [file for file in dataset.files if file.state in ("added", "failed")]
            if dataset.state == "processing" or not waiting:
                raise Refused("the dataset has no file to process")
            if dataset.build and dataset.build.state in UNSENT:
                raise Refused("the dataset is being sent to its corpus")
            for file in waiting:
                file.state, file.reason = "queued", None
            self._save(dataset)
        return dataset

    def pending(self) -> tuple[uuid.UUID, str] | None:
        """The next file to parse: the first waiting one of the oldest dataset that has any."""
        for dataset in self.every():
            for file in dataset.files:
                if file.state in PENDING:
                    return uuid.UUID(dataset.id), file.name
        return None

    def settle(self, dataset_id: uuid.UUID, name: str, state: FileState, reason: str | None = None) -> None:
        """The state of a file of the dataset, as the worker finds it."""
        with self.lock:
            dataset = self.get(dataset_id)
            for file in dataset.files:
                if file.name == name:
                    file.state, file.reason = state, reason
            self._save(dataset)

    def build(self, dataset_id: uuid.UUID, corpus_id: str) -> Dataset:
        """The dataset queued for its corpus: one corpus a dataset, unless sending it there failed."""
        with self.lock:
            dataset = self.get(dataset_id)
            if dataset.state != "processed" or not any(file.state in USABLE for file in dataset.files):
                raise Refused("the dataset is not processed, or none of its files has a text")
            if (last := dataset.build) and last.state in UNSENT:
                raise Refused("the dataset is being sent to its corpus")
            if last and last.state == "sent" and last.corpus_id != corpus_id:
                raise Refused(f"the dataset belongs to the corpus {last.corpus_id}")
            dataset.build = Build(corpus_id)
            self._save(dataset)
        return dataset

    def unsent(self) -> Dataset | None:
        """The next dataset to send: the oldest one that waits."""
        return next((dataset for dataset in self.every() if dataset.build and dataset.build.state in UNSENT), None)

    def settle_build(self, dataset_id: uuid.UUID, state: BuildState, reason: str | None = None) -> None:
        with self.lock:
            dataset = self.get(dataset_id)
            if dataset.build:
                dataset.build.state, dataset.build.reason = state, reason
                self._save(dataset)

    def _open(self, dataset_id: uuid.UUID, name: str) -> Dataset:
        """The dataset, if it takes a new file of this name."""
        dataset = self.get(dataset_id)
        if dataset.state != "draft":
            raise Refused("the dataset's processing has started: it takes no more files")
        if dataset.file(name):
            raise Refused(f"the dataset already holds a file named {name}")
        return dataset

    def _save(self, dataset: Dataset) -> None:
        record = self.folder(uuid.UUID(dataset.id)) / RECORD
        part = record.with_suffix(".part")
        part.write_text(json.dumps(dataclasses.asdict(dataset), ensure_ascii=False, indent=2), encoding="utf-8")
        part.replace(record)


def _check_name(name: str) -> None:
    """A file's name becomes a file here and a folder of the parser's: it must name nothing outside its own folder."""
    if not name or name.startswith(".") or not name.isprintable() or any(mark in name for mark in "/\\"):
        raise BadName("the file's name is empty, starts with a dot or holds a path or a control character")
    if len(name.encode()) > NAME_BYTES:
        raise BadName(f"the file's name is longer than {NAME_BYTES} bytes")
