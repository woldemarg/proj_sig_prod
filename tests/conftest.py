from collections.abc import Iterator

import pytest
from pgtest import migrated


@pytest.fixture(scope="module")
def db_url() -> Iterator[str]:
    """A migrated database shared by one test module."""
    with migrated() as url:
        yield url
