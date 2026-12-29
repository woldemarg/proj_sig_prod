"""The agent process (13 §9): `python -m ig_agent` registers the service's profile set (09 §3.1) and serves the agent's
API. `IG_DATABASE_URL` connects as role `agent`. A database out of reach at the start ends the process, so that it is
restarted."""

import datetime as dt
import logging
import sys
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Annotated

import httpx
import psycopg
import pydantic
import uvicorn
from fastapi import FastAPI
from ig_common import gateway, http, logs, settings, tracing
from ig_common.profiles import register

from ig_agent import api, navigation, turns

log = logging.getLogger("ig_agent")
POOL_SIZE = 8
POOL_WAIT = 5.0  # seconds a request waits for a connection before it is dependency_unavailable
STOP = 5  # seconds from a signal to stop until the streams that are still open are left; Docker kills after ten
SCHEMA_VERSION = 47  # the last migration this release reads; `/ready` needs the database at it or beyond
METRICS = """
SELECT 'sessions' AS name, corpus_id, count(*) AS n FROM agent.sessions GROUP BY 2
UNION ALL SELECT 'turns_' || t.state, s.corpus_id, count(*)
FROM agent.turns t JOIN agent.sessions s USING (session_id) GROUP BY 1, 2
ORDER BY 1, 2
"""


class Settings(tracing.Settings):
    database_url: settings.Secret
    agent_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    agent_http_port: settings.Port = 8087
    # A session is kept so long after its last turn, in seconds: an hour to a century, since what it deletes is gone.
    agent_retention: Annotated[float, pydantic.Field(ge=3600, le=100 * 365 * 86400)] = 90 * 86400.0
    agent_turn_concurrency: pydantic.PositiveInt = 4  # turns at once, each holding one call of the model at a time
    agent_turn_lease: settings.Seconds = 120.0  # so long after its process stopped, a turn is taken for ended
    navigation_api_url: str
    llm_gateway_url: str
    service_token: settings.Secret  # the agent's, for the gateway
    agent_debug: pydantic.DirectoryPath | None = None  # where the exchanges with the model are written, of the corpora
    agent_debug_corpora: str = ""  # named here, with commas between: synthetic ones only, since their text is in them

    @property
    def debug(self) -> dict[str, Path]:
        names = [one.strip() for one in self.agent_debug_corpora.split(",")]
        return {name: self.agent_debug for name in names if name and self.agent_debug}


def create(
    url: str,
    retention: dt.timedelta,
    model: httpx.Client,
    graph: httpx.Client,
    at_once: int,
    lease: float,
    debug: Mapping[str, Path] = MappingProxyType({}),
) -> FastAPI:
    """The agent's API on the database at `url`, connected as role `agent`; a session unused for `retention` is deleted
    when one is opened. A turn asks the gateway through `model` and navigation through `graph`; so many run `at_once`,
    each under a `lease` in seconds. `debug` names, for a corpus, the folder of its exchanges with the model."""
    pool = http.pool(url, size=POOL_SIZE, wait=POOL_WAIT)

    def measured() -> str:
        with pool.connection() as conn:
            return http.gauges((f"ig_agent_{r['name']}", r["corpus_id"], r["n"]) for r in conn.execute(METRICS))

    app = http.create_app(
        "InsightGraph Agent", "1.0.0", ready=lambda: http.migrated(pool, SCHEMA_VERSION), metrics=measured, pool=pool
    )
    app.state.retention = retention
    app.state.turns = turns.Turns(pool, model, graph, at_once, lease, debug)
    app.include_router(api.router)
    return app


def main() -> None:
    config = settings.load(Settings)
    logs.configure("agent")
    tracing.start(config.mlflow_url, "agent", config.trace_days, (turns.Stopped,))
    try:
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            register(conn, "ig_agent")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    app = create(
        config.database_url,
        dt.timedelta(seconds=config.agent_retention),
        gateway.client(config.llm_gateway_url, config.service_token, "agent", timeout=turns.CALL),
        navigation.client(config.navigation_api_url),
        config.agent_turn_concurrency,
        config.agent_turn_lease,
        config.debug,
    )
    host, port = config.agent_http_host, config.agent_http_port
    uvicorn.run(app, host=host, port=port, log_config=None, timeout_graceful_shutdown=STOP)


if __name__ == "__main__":
    main()
