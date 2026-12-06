"""The blob store (02 §6.1, §6.2): each upload a file of the directory, named by its content's SHA-256."""

import hashlib
import os
import tempfile
from pathlib import Path

from ig_common.worker import JobFailed


def store(blobs: Path, digest: str, data: bytes) -> None:
    """`data` as `blobs/<digest>`, whole or not at all: written to a temporary file of the directory, then renamed."""
    fd, temp = tempfile.mkstemp(dir=blobs)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, blobs / digest)
    except BaseException:
        os.unlink(temp)
        raise
    if os.name == "posix":  # the rename is durable once the directory is: before the version that names it commits
        directory = os.open(blobs, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def read(blobs: Path, digest: str) -> bytes:
    """The blob of `digest`; a missing, unreadable or altered one is the job's failure."""
    try:
        data = (blobs / digest).read_bytes()
    except FileNotFoundError:
        raise JobFailed("not_found", "the version's source is not in the blob store", retryable=False) from None
    except OSError as failure:
        message = f"the blob store could not be read: {type(failure).__name__}"
        raise JobFailed("dependency_unavailable", message, retryable=True) from None
    if hashlib.sha256(data).hexdigest() != digest:
        raise JobFailed("content_rejected", "the stored source does not match its content hash", retryable=False)
    return data


def writable(blobs: Path) -> bool:
    return blobs.is_dir() and os.access(blobs, os.W_OK)
