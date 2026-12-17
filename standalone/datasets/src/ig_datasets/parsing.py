"""One file of a dataset made text: a text file is its own, any other is parsed by the knowledge-extraction library.

The library runs in a process of its own for each file (`isolated`): it gives back the memory a long document took, and
a document that kills it fails alone.
"""

import logging
import multiprocessing
import os
import threading
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import NamedTuple

from ig_datasets.store import FileState

TEXT = {".txt", ".md"}
log = logging.getLogger("ig_datasets")


class Outcome(NamedTuple):
    state: FileState
    reason: str | None = None


Parse = Callable[[Path, str], Outcome]  # a dataset's folder and a file's name


def text_path(folder: Path, name: str) -> Path:
    """Where the text of a parsed file is, in the dataset's folder."""
    if Path(name).suffix.lower() in TEXT:
        return folder / "source" / name
    return folder / "bundles" / folder.name / name / "doc.md"


def parse(folder: Path, name: str) -> Outcome:
    """The file's text made ready, and whether it is one a corpus can take."""
    outcome = Outcome("ready") if Path(name).suffix.lower() in TEXT else isolated(extract, folder, name)
    if outcome.state == "failed":
        return outcome
    try:
        text = text_path(folder, name).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Outcome("failed", "the file is not UTF-8 text")
    if "\x00" in text or not text.strip():
        return Outcome("failed", "the file holds no text, or a NUL character")
    return outcome


def extract(folder: Path, name: str) -> Outcome:
    """The file's bundle, written by the library under `bundles`; no model reads its pages, so nothing leaves the
    machine."""
    from data_layer.knowledge_extraction import api  # it loads torch, which only the file's own process should hold

    try:
        result = api.parse(api.LocalStore(folder / "source"), name, api.LocalStore(folder / "bundles"), folder.name)
    except api.UnsupportedInput as refused:
        return Outcome("failed", str(refused))
    except Exception as error:
        log.exception("parsing failed")
        return Outcome("failed", f"{type(error).__name__}: {error}")
    reason = "; ".join(result.reasons) or None
    return Outcome("failed" if result.status == "held" else result.status, reason)


def isolated(run: Parse, folder: Path, name: str) -> Outcome:
    """`run` in a fresh process, which dies with this one; a process that ends without an answer is a failed file."""
    spawn = multiprocessing.get_context("spawn")
    receiver, sender = spawn.Pipe(duplex=False)
    child = spawn.Process(target=_answer, args=(sender, run, folder, name), daemon=True)
    child.start()
    sender.close()  # the child's copy is then the only one, and its death ends the pipe
    try:
        outcome: Outcome = receiver.recv()
    except EOFError:
        child.join()
        return Outcome("failed", f"the parser stopped with code {child.exitcode}; a large file may need more memory")
    finally:
        receiver.close()
    child.join()
    return outcome


def _answer(sender: Connection, run: Parse, folder: Path, name: str) -> None:
    threading.Thread(target=_end_with_parent, daemon=True).start()
    sender.send(run(folder, name))


def _end_with_parent() -> None:
    """A service that was killed cannot end its parser, which would go on writing a bundle the next start writes too."""
    if (parent := multiprocessing.parent_process()) is not None:
        parent.join()
        os._exit(1)
