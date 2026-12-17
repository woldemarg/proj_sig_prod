"""The queues: the files waiting to be parsed, one at a time, and the datasets waiting to be sent to their corpus.

Each queue is a state on disk, so a restart goes on with what is left, the file or the dataset that was interrupted
among it. Each has a thread of its own (`run`): a corpus that is slow to take a dataset holds up no file."""

import logging
import threading
from collections.abc import Callable

from ig_datasets import parsing
from ig_datasets.store import Datasets

log = logging.getLogger("ig_datasets")


def step(datasets: Datasets, parse: parsing.Parse = parsing.parse) -> bool:
    """The next file parsed, its outcome recorded; whether there was one."""
    if (found := datasets.pending()) is None:
        return False
    dataset_id, name = found
    datasets.settle(dataset_id, name, "processing")
    try:
        outcome = parse(datasets.folder(dataset_id), name)
    except Exception as error:  # one file's failure never stops the rest
        log.exception("a file failed")
        outcome = parsing.Outcome("failed", f"{type(error).__name__}: {error}")
    datasets.settle(dataset_id, name, *outcome)
    return True


def run(step: Callable[[], bool], stop: threading.Event, poll: float = 1.0) -> None:
    """A queue's `step` as long as it finds work, and again every `poll` seconds, until `stop` is set."""
    while not stop.is_set():
        try:
            found = step()
        except Exception:  # the folder cannot be read or written now: the service goes on, and so does the queue later
            log.exception("the queue could not go on")
            found = False
        if not found:
            stop.wait(poll)
