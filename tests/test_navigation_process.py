"""The navigation process (07 §9): `python -m ig_navigation` registers its profile set and runs the layout worker as
`navigation`, the writer of its schema, and serves the navigation API as `navigation_reader`, which is ready once the
database answers and the read contracts hold what the release reads (07 §8; PL-34, PL-59)."""

from typing import Any

import ig_navigation.__main__ as navigation
import pytest
from fastapi.testclient import TestClient
from ig_common import settings
from ig_navigation import api, layout
from pgtest import needs_database, role_url, rows
from test_database import ROWS

UNREACHABLE = "postgresql://navigation:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port
NEEDED = {
    "IG_DATABASE_URL": "postgresql://reader",
    "IG_NAVIGATION_LAYOUT_DATABASE_URL": "postgresql://layout",
    "IG_LLM_GATEWAY_URL": "http://gateway",
    "IG_SERVICE_TOKEN": "t",
    "IG_DESCRIPTION_API_URL": "http://description",
}


def started(monkeypatch: pytest.MonkeyPatch, environment: dict[str, str]) -> list[dict[str, Any]]:
    """The options `main` serves with, under `environment`; nothing served when it ends."""
    served: list[dict[str, Any]] = []
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(navigation.uvicorn, "run", lambda app, **options: served.append(options | {"app": app}))
    monkeypatch.setattr(navigation.logs, "configure", lambda service: None)
    navigation.main()
    return served


class Worker:
    """In place of the layout worker: its address as its connection, and what the process did with it."""

    def __init__(self, url: str, producer: str, handlers: dict[str, Any]) -> None:
        self.conn, self.made, self.done = url, (producer, handlers), []

    def start(self, poll_seconds: float) -> None:
        self.done.append(("start", poll_seconds))

    def release(self) -> bool:
        self.done.append(("release",))
        return False


def test_the_process_serves_on_loopback_by_default_and_needs_its_database(monkeypatch: pytest.MonkeyPatch) -> None:
    registered: list[tuple[Any, str]] = []
    workers: list[Worker] = []
    monkeypatch.setattr(navigation, "Worker", lambda *made: workers.append(Worker(*made)) or workers[-1])
    monkeypatch.setattr(navigation, "register", lambda conn, package: registered.append((conn, package)))
    [options] = started(monkeypatch, NEEDED | {"IG_NAVIGATION_MAX_CHARS": "300"})
    assert registered == [("postgresql://layout", "ig_navigation")]  # as the writer, not as the API's reader
    [worker] = workers
    assert worker.made == ("navigation", {layout.JOB: layout.build_layout})
    assert worker.done == [("start", 1.0), ("release",)]  # released once the server has stopped
    state = options.pop("app").state
    (embedder, candidates), chars = state.search, state.max_chars
    assert options == {"host": "127.0.0.1", "port": 8084, "log_config": None}
    assert (str(embedder.base_url), embedder.headers["X-Caller"], embedder.timeout.read) == (
        "http://gateway",
        "navigation",
        2.0,
    )
    assert (candidates, chars) == (200, 300)
    config = settings.load(navigation.Settings, NEEDED)
    bounds = config.navigation_max_nodes, config.navigation_max_edges, config.navigation_statement_timeout
    assert bounds == (200, 1000, 5.0)  # 07 §9
    assert (config.navigation_search_candidates, config.navigation_search_deadline) == (200, 2.0)
    for name in NEEDED:
        with pytest.raises(settings.SettingsError, match=f"{name} is missing"):
            settings.load(navigation.Settings, {k: v for k, v in NEEDED.items() if k != name})


def test_the_process_ends_when_it_cannot_register_its_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as ended:
        started(monkeypatch, NEEDED | {"IG_NAVIGATION_LAYOUT_DATABASE_URL": UNREACHABLE})
    assert ended.value.code == 1  # its restart policy starts it again, as the other processes


@needs_database
def test_the_process_registers_its_profiles_the_same_twice(db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    environment = NEEDED | {"IG_NAVIGATION_LAYOUT_DATABASE_URL": role_url(db_url, "navigation")}
    assert len(started(monkeypatch, environment) + started(monkeypatch, environment)) == 2
    registered = "SELECT profile_id, config FROM pipeline_api.profiles_v1 WHERE kind = 'layout'"
    [(profile_id, config)] = rows(db_url, registered)
    assert profile_id.startswith("layout:packed@") and config == {"algorithm": "packed"}  # 07 §5


def test_what_the_api_reads_is_in_the_catalogue_with_every_column_of_what_it_passes_through() -> None:
    """Each column of a contract that `READS` names is one 10 §8 gives it; node details pass a passport and a summary
    through as the views give them (07 §6.1), so `/ready` needs every column of those two (PL-34)."""
    catalogued = {contract: columns for contract, _, columns, _ in ROWS}
    named = {view: names.split() for view, names in api.READS.items() if view in catalogued}  # not its own tables
    assert [f"{view}.{name}" for view, names in named.items() for name in names if name not in catalogued[view]] == []
    for view in ("description_api.passports_v1", "description_api.summaries_v1"):
        assert named[view] == catalogued[view], view


@needs_database
def test_the_api_is_ready_on_the_read_contracts_and_not_ready_while_one_lacks_what_it_reads(
    db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(api.create(role_url(db_url, "navigation_reader"), 1, 1, 1.0)) as client:
        assert client.get("/ready").status_code == 200
        monkeypatch.setitem(api.READS, "graph_api.epochs_v1", api.READS["graph_api.epochs_v1"] + " basis")
        monkeypatch.setitem(api.READS, "graph_api.no_such_v1", "corpus_id")
        monkeypatch.setattr(api, "CALLS", [*api.CALLS, "ingestion_api.lexical_search_v1(text)"])
        assert [client.get("/ready").status_code for _ in range(2)] == [503, 503]  # a process that is not ready
    [record] = [
        r for r in caplog.records if r.getMessage() == "the read contracts lack what this release reads"
    ]  # once
    missing = ["graph_api.epochs_v1.basis", "graph_api.no_such_v1.corpus_id", "ingestion_api.lexical_search_v1(text)"]
    assert record.missing == missing  # type: ignore[attr-defined]
