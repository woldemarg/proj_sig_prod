from collections.abc import Iterator
from pathlib import Path

import pytest
from graphtest import start_graph
from ingestiontest import EMBEDDING
from pgtest import connect, migrated
from pipelinetest import PROFILE, bind


@pytest.fixture(scope="module")
def db_url() -> Iterator[str]:
    """A migrated database shared by one test module."""
    with migrated() as url:
        yield url


@pytest.fixture
def unsettled(monkeypatch: pytest.MonkeyPatch) -> None:
    """An agent's draft is written once more whatever it cites: in the scripts of the second writing all that is read
    lies in one document, and a draft that cites it would be the answer."""
    monkeypatch.setattr("ig_agent.loop.settles", lambda *_: False)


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


@pytest.fixture
def growth(url: str) -> str:
    """Corpus `c` binds the growth parity profile and the embedding profile of the chunks `add` writes; the growth
    profile's id."""
    profile = start_graph(url)
    assert bind(url, name="p", growth=profile, embedding={})["embedding"] == EMBEDDING
    return profile
