"""The agent process (13 §9): `python -m ig_agent` registers its profiles as role `agent` and serves the agent's API;
and the graph library it runs a turn on, on the services' Python: a graph of two nodes, its state and its stream
(docs/agent/07 §1)."""

import datetime as dt
import operator
from typing import Annotated, Any, TypedDict

import ig_agent.__main__ as agent
import pytest
from ig_common import settings
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite
from pgtest import MIGRATIONS, needs_database, role_url, rows

UNREACHABLE = "postgresql://agent:unused@127.0.0.1:1/none?connect_timeout=2"  # a closed port
OTHERS = {  # what it calls, which nothing asks at the start
    "IG_NAVIGATION_API_URL": "http://127.0.0.1:1",
    "IG_LLM_GATEWAY_URL": "http://127.0.0.1:1",
    "IG_SERVICE_TOKEN": "t",
}


def started(monkeypatch: pytest.MonkeyPatch, **environment: str) -> list[dict[str, Any]]:
    """The options `main` serves with, under `environment`; nothing served when it ends."""
    served: list[dict[str, Any]] = []
    for name, value in (OTHERS | environment).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(agent.uvicorn, "run", lambda app, **options: served.append(options | {"app": app}))
    monkeypatch.setattr(agent.logs, "configure", lambda service: None)
    agent.main()
    return served


def test_the_release_is_ready_from_its_own_last_migration() -> None:
    assert max(int(one.name[:4]) for one in MIGRATIONS.glob("*_agent_*.sql")) == agent.SCHEMA_VERSION


def test_the_process_ends_when_it_cannot_register_its_profiles(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as ended:
        started(monkeypatch, IG_DATABASE_URL=UNREACHABLE)
    assert ended.value.code == 1  # its restart policy starts it again, as the other processes


def test_the_process_needs_its_database() -> None:
    with pytest.raises(settings.SettingsError, match="IG_DATABASE_URL is missing"):
        settings.load(agent.Settings, OTHERS)


@pytest.mark.parametrize("seconds", ["90", "1e12"])  # days taken for seconds; more than a date can go back
def test_a_retention_that_would_delete_what_is_used_or_that_no_date_holds_refuses_the_start(seconds: str) -> None:
    with pytest.raises(settings.SettingsError, match="IG_AGENT_RETENTION is invalid"):
        settings.load(agent.Settings, OTHERS | {"IG_DATABASE_URL": UNREACHABLE, "IG_AGENT_RETENTION": seconds})


@needs_database
def test_the_process_serves_on_loopback_and_registers_a_profile_for_each_window_the_same_twice(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    environment = {"IG_DATABASE_URL": role_url(db_url, "agent"), "IG_AGENT_RETENTION": "3600"}
    traced: list[tuple[Any, ...]] = []
    monkeypatch.setattr(agent.tracing, "start", lambda *given: traced.append(given))
    given = {"IG_MLFLOW_URL": "http://m", "IG_TRACE_DAYS": "3"}
    [options, _] = started(monkeypatch, **environment, **given) + started(monkeypatch, **environment)
    assert traced[0] == ("http://m", "agent", 3, (agent.turns.Stopped,))
    assert options.pop("app").state.retention == dt.timedelta(hours=1)
    ends = options.pop("timeout_graceful_shutdown")
    assert options == {"host": "127.0.0.1", "port": 8087, "log_config": None}
    assert 0 < ends < 10  # a turn's stream does not hold the process until Docker kills it
    registered = rows(db_url, "SELECT name FROM pipeline_api.profiles_v1 WHERE kind = 'agent' ORDER BY 1")
    assert registered == [("window-200k",), ("window-32k",), ("window-64k",)]


class State(TypedDict):
    said: Annotated[list[str], operator.add]


def test_the_graph_library_runs_a_graph_and_streams_what_its_nodes_write_as_they_write_it() -> None:
    order: list[str] = []

    def first(state: State) -> dict[str, Any]:
        get_stream_writer()("row")
        order.append("after the row")
        return {"said": ["first"]}

    def again(state: State) -> dict[str, Any]:
        return {"said": Overwrite(["again"])}  # a hand-off: the history starts anew in one key

    graph: Any = StateGraph(State)
    graph.add_node("first", first)
    graph.add_node("again", again)
    graph.add_edge(START, "first")
    graph.add_edge("first", "again")
    graph.add_edge("again", END)
    seen = []
    for mode, chunk in graph.compile().stream({"said": ["given"]}, stream_mode=["custom", "values"]):
        seen.append((mode, chunk))
    assert seen == [
        ("values", {"said": ["given"]}),
        ("custom", "row"),
        ("values", {"said": ["given", "first"]}),
        ("values", {"said": ["again"]}),
    ]
