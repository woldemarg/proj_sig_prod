"""The navigation process (07 §9): `python -m ig_navigation` serves the navigation API, which is ready once the
database answers and the read contracts hold what the release reads (07 §8; PL-34)."""

from typing import Any

import ig_navigation.__main__ as navigation
import pytest
from fastapi.testclient import TestClient
from ig_common import settings
from ig_navigation import api
from pgtest import needs_database, role_url


def test_the_process_serves_on_loopback_by_default_and_needs_its_database(monkeypatch: pytest.MonkeyPatch) -> None:
    served: list[Any] = []
    monkeypatch.setattr(navigation.uvicorn, "run", lambda app, **options: served.append(options | {"app": app}))
    monkeypatch.setattr(navigation.logs, "configure", lambda service: None)
    needed = {"IG_DATABASE_URL": "postgresql://unused", "IG_LLM_GATEWAY_URL": "http://gateway", "IG_SERVICE_TOKEN": "t"}
    for name, value in needed.items():
        monkeypatch.setenv(name, value)
    navigation.main()
    [options] = served
    embedder, candidates = options.pop("app").state.search
    assert options == {"host": "127.0.0.1", "port": 8084, "log_config": None}
    assert (str(embedder.base_url), embedder.headers["X-Caller"], embedder.timeout.read) == (
        "http://gateway",
        "navigation",
        2.0,
    )
    assert candidates == 200
    config = settings.load(navigation.Settings, needed)
    bounds = config.navigation_max_nodes, config.navigation_max_edges, config.navigation_statement_timeout
    assert bounds == (200, 1000, 5.0)  # 07 §9
    assert (config.navigation_search_candidates, config.navigation_search_deadline) == (200, 2.0)
    for name in needed:
        with pytest.raises(settings.SettingsError, match=f"{name} is missing"):
            settings.load(navigation.Settings, {k: v for k, v in needed.items() if k != name})


@needs_database
def test_the_api_is_ready_on_the_read_contracts_and_not_ready_while_one_lacks_what_it_reads(
    db_url: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with TestClient(api.create(role_url(db_url, "navigation"), 1, 1, 1.0)) as client:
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
