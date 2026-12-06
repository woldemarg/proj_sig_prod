"""The graph process (04 §9; plan decision 11): `python -m ig_graph` registers the service's profile set (09 §3.1),
serves `/health`, `/ready` and `/metrics` on the main thread and runs two workers on daemon threads, `graph-latent`
and `graph-structural` (04 §9), so that a structural build never waits behind a growth. When the server stops, the
jobs being run go back to the queue (11 §9); a batch stopped part-way rolls back.

`IG_DATABASE_URL` connects as role `graph`. `/metrics` gives the statistics that `growth_log` holds of each corpus's
latest batch (04 §4). ponytail: one job at a time a role; the epoch lag is the coordinator's corpus metric.
"""

import logging
import sys

import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import register
from ig_common.worker import Handler, Worker, serving
from psycopg_pool import ConnectionPool

from ig_graph import epochs, latent, structural

log = logging.getLogger("ig_graph")
SCHEMA_VERSION = 22  # the last migration this release reads; `/ready` needs the database at it or beyond
HANDLERS: dict[str, Handler] = {latent.JOB: latent.grow, epochs.JOB: epochs.publish}  # `graph-latent`
LATEST = """
SELECT DISTINCT ON (r.corpus_id) r.corpus_id, l.statistics
FROM graph.growth_log l JOIN graph.growth_runs r USING (growth_run)
WHERE r.state = 'active' AND l.batch_seq IS NOT NULL ORDER BY r.corpus_id, l.batch_seq DESC
"""  # a consolidation logs no batch; a run being built is not the corpus's
# the chunks retired since the active run's last regrow (whose jobs log cause `rebuild`), to the current chunks: the
# drift its centroids carry, which a regrow removes (04 §7.4)
RETIRED = """
SELECT r.corpus_id, (
    SELECT count(*) FILTER (WHERE c.retired_batch_seq <= r.applied_batch_seq AND c.retired_batch_seq > coalesce((
               SELECT max(l.batch_seq) FROM graph.growth_log l
               WHERE l.growth_run = r.growth_run AND l.result->>'cause' = 'rebuild'), 0))::float8
           / nullif(count(*) FILTER (WHERE c.retired_batch_seq IS NULL OR c.retired_batch_seq > r.applied_batch_seq), 0)
    FROM ingestion_api.chunks_v1 c WHERE c.corpus_id = r.corpus_id AND c.batch_seq <= r.applied_batch_seq
) AS ratio
FROM graph.growth_runs r WHERE r.state = 'active'
"""


class Settings(settings.Settings):
    database_url: str
    graph_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published before the proxy
    graph_http_port: settings.Port = 8082
    graph_poll_seconds: settings.Seconds = 1.0


def _metrics(pool: ConnectionPool[http.Conn]) -> str:
    """Every number of each corpus's latest batch statistics and counts, one gauge family per name, and its retired
    ratio (IM-38)."""
    families: dict[str, list[str]] = {}
    with pool.connection() as conn:
        for row in conn.execute(LATEST):
            for name, value in (row["statistics"] | row["statistics"]["counts"]).items():
                if isinstance(value, int | float):  # not the numeric settings, nor a cold start's threshold
                    sample = f'ig_graph_batch_{name}{{corpus_id="{row["corpus_id"]}"}} {value}'
                    families.setdefault(name, []).append(sample)
        retired = [
            f'ig_graph_retired_ratio{{corpus_id="{r["corpus_id"]}"}} {r["ratio"]}'
            for r in conn.execute(RETIRED)
            if r["ratio"] is not None
        ]
    gauges = "".join(f"# TYPE ig_graph_batch_{name} gauge\n" + "\n".join(s) + "\n" for name, s in families.items())
    return gauges + ("# TYPE ig_graph_retired_ratio gauge\n" + "\n".join(retired) + "\n" if retired else "")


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


def main() -> None:
    """The profile set registered, the workers started, then the server; a database out of reach at the start ends
    the process, so that it is restarted rather than serve without its workers. On SIGTERM the server returns and the
    jobs being run go back to the queue (11 §9)."""
    config = settings.load(Settings)
    logs.configure("graph")
    try:
        latent_worker = Worker(config.database_url, "graph", HANDLERS)
        structural_worker = Worker(config.database_url, "graph", {structural.JOB: structural.build})
        register(latent_worker.conn, "ig_graph")
    except Exception:
        log.exception("the worker stopped")
        sys.exit(1)
    latent_worker.start(config.graph_poll_seconds)
    structural_worker.start(config.graph_poll_seconds)
    app = create(config.database_url)
    with serving(latent_worker, structural_worker):
        uvicorn.run(app, host=config.graph_http_host, port=config.graph_http_port, log_config=None)


if __name__ == "__main__":
    main()
