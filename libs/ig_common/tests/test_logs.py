import json
import logging
from collections.abc import Iterator

import pytest
from ig_common.logs import configure


@pytest.fixture(autouse=True)
def root() -> Iterator[None]:
    """The root logger as it was: `configure` binds a handler to this test's captured stdout, closed after it."""
    handlers, level = logging.root.handlers[:], logging.root.level
    yield
    logging.root.handlers[:] = handlers
    logging.root.setLevel(level)


def last_line(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    doc: dict[str, object] = json.loads(lines[0])
    return doc


def test_one_json_line_with_ecs_names_and_the_context_given(capsys: pytest.CaptureFixture[str]) -> None:
    configure("coordinator", "debug")
    logging.getLogger("queue").info("claimed %s", "a job", extra={"job_id": "j-1", "corpus_id": "c-1"})
    doc = last_line(capsys)
    assert doc["message"] == "claimed a job"
    assert doc["log.level"] == "info"
    assert doc["log.logger"] == "queue"
    assert doc["service.name"] == "coordinator"
    assert doc["job_id"] == "j-1" and doc["corpus_id"] == "c-1"
    assert "correlation_id" not in doc
    assert str(doc["@timestamp"]).endswith("Z")


def test_the_level_filters(capsys: pytest.CaptureFixture[str]) -> None:
    configure("coordinator", "warning")
    logging.getLogger("queue").info("hidden")
    logging.getLogger("queue").warning("shown")
    assert last_line(capsys)["message"] == "shown"


def test_an_exception_stays_in_the_same_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure("graph")
    try:
        raise ZeroDivisionError("boom")
    except ZeroDivisionError:
        logging.getLogger("worker").exception("job failed")
    doc = last_line(capsys)
    assert doc["log.level"] == "error"
    assert "ZeroDivisionError: boom" in str(doc["error.stack_trace"])
