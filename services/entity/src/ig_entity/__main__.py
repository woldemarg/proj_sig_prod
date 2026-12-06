"""The entity process (03 §9; PL-28): `python -m ig_entity` registers the service's profile set (09 §3.1) and serves
`/health`, `/ready` and `/metrics` on the main thread. The extractor and resolver threads arrive with their jobs
(plan WP3.4, WP3.5). `IG_DATABASE_URL` connects as role `entity`.
"""

import logging
import sys

import psycopg
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register

log = logging.getLogger("ig_entity")
SCHEMA_VERSION = 20  # the last migration this release reads; `/ready` needs the database at it or beyond


class Settings(settings.Settings):
    database_url: str
    entity_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published before the proxy
    entity_http_port: settings.Port = 8083


def create(url: str) -> FastAPI:
    """Health and readiness on the database at `url`, connected as role `entity`."""
    pool = http.pool(url, size=2, wait=5.0)
    return http.create_app(
        "InsightGraph Entity", "1.0.0", ready=lambda: http.migrated(pool, SCHEMA_VERSION), metrics=lambda: "", pool=pool
    )


def main() -> None:
    """The profile set registered, then the server; a database out of reach at the start ends the process, so that it
    is restarted."""
    config = settings.load(Settings)
    logs.configure("entity")
    try:
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            register(conn, "ig_entity")
    except Exception:
        log.exception("the profile set was not registered")
        sys.exit(1)
    uvicorn.run(
        create(config.database_url), host=config.entity_http_host, port=config.entity_http_port, log_config=None
    )


if __name__ == "__main__":
    main()
