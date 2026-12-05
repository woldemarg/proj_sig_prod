"""The graph process (04 §9; plan decision 11): `python -m ig_graph` serves `/health`, `/ready` and `/metrics` on the
main thread and runs the `graph-latent` worker on a daemon thread, which registers the service's profile set (09 §3.1)
and ends with the process: a batch stopped part-way rolls back.

`IG_DATABASE_URL` connects as role `graph`. `/metrics` gives the statistics that `growth_log` holds of each corpus's
latest batch (04 §4). ponytail: one worker thread, one job at a time; the epoch lag is the coordinator's corpus metric.
"""

import dataclasses
import json
import logging
import os
import threading
from importlib.resources import files
from typing import Any

import psycopg
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.worker import Handler, Worker
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from ig_graph import epochs, latent

log = logging.getLogger("ig_graph")
SCHEMA_VERSION = 16  # the last migration this release reads; `/ready` needs the database at it or beyond
HANDLERS: dict[str, Handler] = {latent.JOB: latent.grow, epochs.JOB: epochs.publish}
LATEST = """
SELECT DISTINCT ON (r.corpus_id) r.corpus_id, l.statistics
FROM graph.growth_log l JOIN graph.growth_runs r USING (growth_run)
WHERE r.state = 'active' AND l.batch_seq IS NOT NULL ORDER BY r.corpus_id, l.batch_seq DESC
"""  # a consolidation logs no batch; a run being built is not the corpus's (Stage 3)


@dataclasses.dataclass(frozen=True)
class Settings:
    database_url: str
    graph_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published before the proxy
    graph_http_port: int = 8082
    graph_poll_seconds: float = 1.0


def register(conn: psycopg.Connection[Any]) -> list[str]:
    """The service's default profile set registered (idempotent: a profile is its content's hash); their ids."""
    profiles = json.loads(files("ig_graph").joinpath("profiles.json").read_text(encoding="utf-8"))
    query, ids = "SELECT pipeline.register_profile(%s, %s, %s)", []
    for profile in profiles:
        [(profile_id,)] = conn.execute(query, (profile["kind"], profile["name"], Jsonb(profile["config"]))).fetchall()
        ids.append(str(profile_id))
    return ids


def _metrics(pool: ConnectionPool[http.Conn]) -> str:
    """Every number of each corpus's latest batch statistics and counts, one gauge family per name."""
    families: dict[str, list[str]] = {}
    with pool.connection() as conn:
        for row in conn.execute(LATEST):
            for name, value in (row["statistics"] | row["statistics"]["counts"]).items():
                if isinstance(value, int | float):  # not the numeric settings, nor a cold start's threshold
                    sample = f'ig_graph_batch_{name}{{corpus_id="{row["corpus_id"]}"}} {value}'
                    families.setdefault(name, []).append(sample)
    return "".join(f"# TYPE ig_graph_batch_{name} gauge\n" + "\n".join(s) + "\n" for name, s in families.items())


def create(url: str) -> FastAPI:
    """Health, readiness and the batch statistics on the database at `url`, connected as role `graph`."""
    pool = http.pool(url, size=2, wait=5.0)
    return http.create_app(
        "InsightGraph Graph",
        "1.0.0",
        ready=lambda: http.migrated(pool, SCHEMA_VERSION),
        metrics=lambda: _metrics(pool),
        pool=pool,
    )


def run(url: str, poll_seconds: float) -> None:
    """The service's profile set registered, then the worker loop. A database out of reach at the start, or an error
    the loop does not absorb, ends the process, so that it is restarted rather than serve without a worker."""
    try:
        with Worker(url, "graph", HANDLERS) as worker:
            register(worker.conn)
            worker.run(threading.Event(), poll_seconds)
    except Exception:
        log.exception("the worker stopped")
        os._exit(1)


def main() -> None:
    config = settings.load(Settings)
    logs.configure("graph")
    loop = (config.database_url, config.graph_poll_seconds)
    threading.Thread(target=run, args=loop, name="worker", daemon=True).start()
    uvicorn.run(create(config.database_url), host=config.graph_http_host, port=config.graph_http_port, log_config=None)


if __name__ == "__main__":
    main()
