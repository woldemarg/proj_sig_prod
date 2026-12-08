"""The analytics process (05 §9): `python -m ig_analytics` registers the service's profile set (09 §3.1) and serves
`/health`, `/ready` and `/metrics`. `IG_DATABASE_URL` connects as role `analytics`. A database out of reach at the
start ends the process, so that it is restarted. ponytail: no worker and no metrics until the run's handler (WP6.7).
"""

import logging
import sys

import psycopg
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register

log = logging.getLogger("ig_analytics")
SCHEMA_VERSION = 29  # the last migration this release reads; `/ready` needs the database at it or beyond


class Settings(settings.Settings):
    database_url: settings.Secret
    analytics_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published
    analytics_http_port: settings.Port = 8085


def create(url: str) -> FastAPI:
    """Health and readiness on the database at `url`, connected as role `analytics`."""
    pool = http.pool(url, size=1, wait=5.0)
    return http.create_app(
        "InsightGraph Analytics",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION),
        metrics=lambda: "",
        pool=pool,
    )


def main() -> None:
    config = settings.load(Settings)
    logs.configure("analytics")
    try:
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            register(conn, "ig_analytics")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    uvicorn.run(
        create(config.database_url), host=config.analytics_http_host, port=config.analytics_http_port, log_config=None
    )


if __name__ == "__main__":
    main()
