"""The agent process (13 §9): `python -m ig_agent` registers the service's profile set (09 §3.1) and serves the agent's
API. `IG_DATABASE_URL` connects as role `agent`. A database out of reach at the start ends the process, so that it is
restarted."""

import datetime as dt
import logging
import sys
from typing import Annotated

import psycopg
import pydantic
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register

from ig_agent import api

log = logging.getLogger("ig_agent")
POOL_SIZE = 8
POOL_WAIT = 5.0  # seconds a request waits for a connection before it is dependency_unavailable
SCHEMA_VERSION = 45  # the last migration this release reads; `/ready` needs the database at it or beyond
METRICS = "SELECT corpus_id, count(*) AS sessions FROM agent.sessions GROUP BY 1 ORDER BY 1"


class Settings(settings.Settings):
    database_url: settings.Secret
    agent_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    agent_http_port: settings.Port = 8087
    # A session is kept so long after its last turn, in seconds: an hour to a century, since what it deletes is gone.
    agent_retention: Annotated[float, pydantic.Field(ge=3600, le=100 * 365 * 86400)] = 90 * 86400.0


def create(url: str, retention: dt.timedelta) -> FastAPI:
    """The agent's API on the database at `url`, connected as role `agent`; a session unused for `retention` is deleted
    when one is opened."""
    pool = http.pool(url, size=POOL_SIZE, wait=POOL_WAIT)

    def measured() -> str:
        with pool.connection() as conn:
            return http.gauges(("ig_agent_sessions", r["corpus_id"], r["sessions"]) for r in conn.execute(METRICS))

    app = http.create_app(
        "InsightGraph Agent", "1.0.0", ready=lambda: http.migrated(pool, SCHEMA_VERSION), metrics=measured, pool=pool
    )
    app.state.retention = retention
    app.include_router(api.router)
    return app


def main() -> None:
    config = settings.load(Settings)
    logs.configure("agent")
    try:
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            register(conn, "ig_agent")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    app = create(config.database_url, dt.timedelta(seconds=config.agent_retention))
    uvicorn.run(app, host=config.agent_http_host, port=config.agent_http_port, log_config=None)


if __name__ == "__main__":
    main()
