"""One file of a dataset made text: a text file is its own, any other is parsed by the knowledge-extraction library.

The library runs in a process of its own for each file (`isolated`): it gives back the memory a long document took, and
a document that kills it fails alone. With a vision model (`Vlm`), served by Ollama on this machine, the library has it
read the scanned pages whole and describe the pictures; without one, OCR reads the scanned pages.
"""

import functools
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


class Vlm(NamedTuple):
    """A vision model as `ollama list` names it, and the Ollama server's address; None is the library's own,
    this machine's."""

    model: str
    base_url: str | None = None


Parse = Callable[[Path, str], Outcome]  # a dataset's folder and a file's name


def text_path(folder: Path, name: str) -> Path:
    """Where the text of a parsed file is, in the dataset's folder."""
    if Path(name).suffix.lower() in TEXT:
        return folder / "source" / name
    return folder / "bundles" / folder.name / name / "doc.md"


def parse(folder: Path, name: str, vlm: Vlm | None = None) -> Outcome:
    """The file's text made ready, and whether it is one a corpus can take; `vlm`, the model that reads its pictures
    and scanned pages, if any."""
    if Path(name).suffix.lower() in TEXT:
        outcome = Outcome("ready")
    else:
        outcome = isolated(functools.partial(extract, vlm=vlm), folder, name)
    if outcome.state == "failed":
        return outcome
    try:
        text = text_path(folder, name).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Outcome("failed", "the file is not UTF-8 text")
    if "\x00" in text or not text.strip():
        return Outcome("failed", "the file holds no text, or a NUL character")
    return outcome


def extract(folder: Path, name: str, vlm: Vlm | None = None) -> Outcome:
    """The file's bundle, written by the library under `bundles`, its pages read on this machine: by `vlm` through
    Ollama, or by OCR. An Ollama that is away, or a model it lacks or that reads no images, fails the file, and the
    reason says which."""
    from data_layer.knowledge_extraction import api  # it loads torch, which only the file's own process should hold

    source, bundles = api.LocalStore(folder / "source"), api.LocalStore(folder / "bundles")
    try:
        config = api.OllamaConfig(model=vlm.model, base_url=vlm.base_url) if vlm else None
        result = api.parse(source, name, bundles, folder.name, vlm=config)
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
