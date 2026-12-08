"""The analytics process (05 §9): `python -m ig_analytics` registers the service's profile set (09 §3.1), serves
`/health`, `/ready` and `/metrics` on its main thread and runs one worker of `analytics.detect_communities` on another.
`IG_DATABASE_URL` connects as role `analytics`. A database out of reach at the start ends the process, so that it is
restarted. When the server stops, the run being computed goes back to the queue (11 §9). `/metrics` gives the numbers
of each corpus's current run (`runs.metrics`).
"""

import logging
import sys

import psycopg
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register
from ig_common.worker import Worker, serving
from psycopg_pool import ConnectionPool
from pydantic import NonNegativeInt

from ig_analytics import run

log = logging.getLogger("ig_analytics")
SCHEMA_VERSION = 29  # the last migration this release reads; `/ready` needs the database at it or beyond
CURRENT = "SELECT r.corpus_id, r.metrics FROM analytics.current_run c JOIN analytics.runs r USING (run_id) ORDER BY 1"


class Settings(settings.Settings):
    database_url: settings.Secret
    analytics_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published
    analytics_http_port: settings.Port = 8085
    analytics_poll_seconds: settings.Seconds = 1.0
    analytics_export_timeout: settings.Seconds = 300.0  # each statement of a run's export (05 §9)
    analytics_keep_runs: NonNegativeInt = 3  # earlier runs whose rows are kept beside the current one (PL-54)


def _metrics(pool: ConnectionPool[http.Conn]) -> str:
    """Every number of each corpus's current run, one gauge family per name; a nested number is named by its path."""
    families: dict[str, list[str]] = {}
    with pool.connection() as conn:
        for row in conn.execute(CURRENT):
            for name, value in row["metrics"].items():
                for part, number in value.items() if isinstance(value, dict) else [("", value)]:
                    if isinstance(number, int | float):  # not a ratio a run without a predecessor leaves null
                        family = f"ig_analytics_run_{name}" + (f"_{part}" if part else "")
                        families.setdefault(family, []).append(f'{family}{{corpus_id="{row["corpus_id"]}"}} {number}')
    return "".join(f"# TYPE {name} gauge\n" + "\n".join(samples) + "\n" for name, samples in families.items())


def create(url: str) -> FastAPI:
    """Health, readiness and the current runs' numbers on the database at `url`, connected as role `analytics`."""
    pool = http.pool(url, size=1, wait=5.0)
    return http.create_app(
        "InsightGraph Analytics",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION),
        metrics=lambda: _metrics(pool),
        pool=pool,
    )


def main() -> None:
    config = settings.load(Settings)
    logs.configure("analytics")
    try:
        handler = run.handler(config.analytics_export_timeout, config.analytics_keep_runs)
        worker = Worker(config.database_url, "analytics", {run.JOB: handler})
        register(worker.conn, "ig_analytics")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    worker.start(config.analytics_poll_seconds)
    app = create(config.database_url)
    with serving(worker):
        uvicorn.run(app, host=config.analytics_http_host, port=config.analytics_http_port, log_config=None)


if __name__ == "__main__":
    main()
