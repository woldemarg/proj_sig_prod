"""The description process (06 §9): `python -m ig_description` registers the service's profile set (09 §3.1), serves
`/health`, `/ready` and `/metrics` on its main thread and runs one worker of the two passport jobs,
`description.refresh_concepts` and `description.refresh_communities`, on another.
`IG_DATABASE_URL` connects as role `description`. A database out of reach at the start ends the process, so that it is
restarted. When the server stops, the job being run goes back to the queue (11 §9). ponytail: no metrics yet; the
passports and summaries by state arrive with the summaries (Stage 8).
"""

import logging
import sys

import psycopg
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register
from ig_common.worker import Worker, serving

from ig_description import communities, concepts

log = logging.getLogger("ig_description")
SCHEMA_VERSION = 30  # the last migration this release reads; `/ready` needs the database at it or beyond


class Settings(settings.Settings):
    database_url: settings.Secret
    description_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published
    description_http_port: settings.Port = 8086
    description_poll_seconds: settings.Seconds = 1.0


def create(url: str) -> FastAPI:
    """Health and readiness on the database at `url`, connected as role `description`."""
    pool = http.pool(url, size=1, wait=5.0)
    return http.create_app(
        "InsightGraph Description",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION),
        metrics=lambda: "",
        pool=pool,
    )


def main() -> None:
    config = settings.load(Settings)
    logs.configure("description")
    try:
        handlers = {concepts.JOB: concepts.refresh_concepts, communities.JOB: communities.refresh_communities}
        worker = Worker(config.database_url, "description", handlers)
        register(worker.conn, "ig_description")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    worker.start(config.description_poll_seconds)
    app = create(config.database_url)
    with serving(worker):
        uvicorn.run(app, host=config.description_http_host, port=config.description_http_port, log_config=None)


if __name__ == "__main__":
    main()
