"""ING-1 to ING-3 as `api.decide` takes them: whether an upload repeats its document's current version, and the
document it duplicates (02 §6.1)."""

import uuid

import pytest
from ig_ingestion.api import decide

ORIGINAL = uuid.uuid4()
CURRENT = {"content_hash": "a" * 64, "state": "ready"}
DUPLICATE = {"content_hash": "a" * 64, "state": "duplicate"}


@pytest.mark.parametrize(
    ("current", "digest", "found", "expected", "asked"),
    [
        ({}, "a" * 64, None, (False, None), True),  # a new document: version 1
        ({}, "a" * 64, ORIGINAL, (False, ORIGINAL), True),  # a new document whose content another holds: a duplicate
        (CURRENT, "a" * 64, ORIGINAL, (True, None), False),  # its own current content again (ING-1)
        (CURRENT, "b" * 64, ORIGINAL, (False, None), False),  # new content of a known document: its next version
        (DUPLICATE, "a" * 64, ORIGINAL, (True, ORIGINAL), True),  # a duplicate's content, still held by its original
        (DUPLICATE, "a" * 64, None, (False, None), True),  # held by no current document any more: a version of its own
    ],
)
def test_an_upload_repeats_its_current_version_or_becomes_a_version_or_a_duplicate(
    current: dict[str, str], digest: str, found: uuid.UUID | None, expected: tuple[bool, uuid.UUID | None], asked: bool
) -> None:
    lookups = []

    def find() -> uuid.UUID | None:
        lookups.append(digest)
        return found

    assert decide(current, digest, find) == expected
    assert bool(lookups) == asked  # the corpus is searched for a new document or a duplicate's content only
