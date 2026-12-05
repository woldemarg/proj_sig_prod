from collections.abc import Iterator
from pathlib import Path

import pytest
from pgtest import connect, migrated
from pipelinetest import PROFILE


@pytest.fixture(scope="module")
def db_url() -> Iterator[str]:
    """A migrated database shared by one test module."""
    with migrated() as url:
        yield url


@pytest.fixture
def blobs(tmp_path: Path) -> Path:
    """An empty blob store."""
    path = tmp_path / "blobs"
    path.mkdir()
    return path


@pytest.fixture
def url() -> Iterator[str]:
    """A migrated database of one test, with corpus `c` and the growth profile `PROFILE`."""
    with migrated() as url, connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('c', 'test')")
        assert conn.execute("SELECT pipeline.register_profile('growth', 'test', '{}')").fetchone() == (PROFILE,)
        yield url
