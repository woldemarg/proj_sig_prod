"""A processed dataset sent to a corpus through the stack's ingestion API, as its own loader does it: the texts
registered under one submission, then, once none of them waits for the stack's worker, the corpus sealed until nothing
is pending. The stack builds the graph from there.

It can be run again at any point: a document the corpus holds already is registered to no effect, and the submission is
asked for under the same key.
"""

import json
import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ig_datasets import parsing
from ig_datasets.store import USABLE, Dataset, Datasets

POLL = 2.0  # seconds between two reads of the documents still waiting
ITS_OWN = {400, 413, 415, 422}  # a refusal of one document; any other is the whole dataset's
log = logging.getLogger("ig_datasets")


class NotSent(Exception):
    """The stack did not answer, or refused a request; the message says why."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def step(datasets: Datasets, stack: httpx.Client, sleep: Callable[[float], None] = time.sleep) -> bool:
    """The next dataset sent, its outcome recorded; whether there was one."""
    if (dataset := datasets.unsent()) is None:
        return False
    dataset_id = uuid.UUID(dataset.id)
    datasets.settle_build(dataset_id, "sending")
    try:
        left_out = send(stack, dataset, datasets.folder(dataset_id), sleep)
    except NotSent as failure:
        datasets.settle_build(dataset_id, "failed", str(failure))
    except Exception as error:
        log.exception("a dataset was not sent")
        datasets.settle_build(dataset_id, "failed", f"{type(error).__name__}: {error}")
    else:
        datasets.settle_build(dataset_id, "sent", left_out)
    return True


def send(stack: httpx.Client, dataset: Dataset, folder: Path, sleep: Callable[[float], None]) -> str | None:
    """The dataset's texts in its corpus, sealed; which files the corpus did not take, and why, if any."""
    assert dataset.build is not None
    corpus = f"/v1/corpora/{dataset.build.corpus_id}"
    held = _call(stack, "GET", f"{corpus}/documents", params={"limit": 500})["items"]
    if any(document["metadata"].get("dataset_id") != dataset.id for document in held):
        raise NotSent("the corpus holds other documents: a dataset takes a corpus of its own")
    names = [file.name for file in dataset.files if file.state in USABLE]
    submission = _call(
        stack,
        "POST",
        f"{corpus}/submissions",
        json={"label": dataset.title, "declared_documents": len(names)},
        headers={"Idempotency-Key": f"{dataset.id}:{len(names)}"},
    )["submission_id"]
    left_out, waiting = [], {}
    for name in names:
        try:
            answer = _register(stack, corpus, submission, dataset.id, name, parsing.text_path(folder, name))
        except NotSent as refused:
            if refused.status not in ITS_OWN:
                raise
            left_out.append(f"{name}: {refused}")
        else:
            waiting[answer["document_id"]] = name
            if answer["state"] == "duplicate":
                left_out.append(f"{name}: the corpus holds the same text already")
    # ponytail: no bound while the stack's worker is away; a deadline once a dataset is seen waiting for good
    while waiting:
        for document_id, name in list(waiting.items()):
            document = _call(stack, "GET", f"{corpus}/documents/{document_id}")
            if document["state"] in ("registered", "processing"):
                break  # the stack takes them in order, so those after it wait too
            if document["state"] == "failed":
                error = document["versions"][-1]["error"] or {}
                left_out.append(f"{name}: {error.get('message', 'the stack could not process it')}")
            del waiting[document_id]
        else:
            break
        sleep(POLL)
    while _call(stack, "POST", f"{corpus}/batches:seal"):
        pass
    if len(left_out) == len(names):
        raise NotSent("the corpus took no file: " + "; ".join(left_out))
    return "; ".join(left_out) or None


def _register(stack: httpx.Client, corpus: str, submission: str, dataset_id: str, name: str, text: Path) -> Any:
    """The answer to a file's text registered as a document, under the name of the file as it was uploaded."""
    fields = {
        "external_id": name,
        "title": Path(name).stem,
        "media_type": "text/plain" if text.suffix.lower() == ".txt" else "text/markdown",
        "metadata": json.dumps({"dataset_id": dataset_id}),
        "submission_id": submission,
    }
    with text.open("rb") as content:
        return _call(stack, "POST", f"{corpus}/documents", data=fields, files={"file": ("text", content)})


def _call(stack: httpx.Client, method: str, path: str, **request: Any) -> Any:
    """The stack's JSON answer, None for an answer without one; `NotSent` with its reason for an error."""
    try:
        answer = stack.request(method, path, **request)
    except httpx.TransportError as gone:
        raise NotSent(f"the stack does not answer ({type(gone).__name__})") from gone
    if not answer.is_error:
        return answer.json() if answer.content else None
    try:
        message = str(answer.json()["error"]["message"])
    except ValueError, KeyError, TypeError:
        message = "no reason given"
    raise NotSent(f"{message} ({answer.status_code})", answer.status_code)
