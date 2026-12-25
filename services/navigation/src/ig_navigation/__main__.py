"""The navigation process (07 §9): `python -m ig_navigation` registers the service's profile set (09 §3.1; the `packed`
layout profile) and serves the navigation API. `IG_DATABASE_URL` connects the API as role `navigation_reader`, which
writes nothing; `IG_NAVIGATION_LAYOUT_DATABASE_URL` connects as role `navigation`, the writer of the service's schema,
which registers the profiles and runs one worker of `navigation.build_layout` on another thread (PL-59). A database out
of reach at the start ends the process, so that it is restarted. When the server stops, the layout being built goes back
to the queue (11 §9). `IG_LLM_GATEWAY_URL` and `IG_SERVICE_TOKEN` reach the LLM gateway as caller
`navigation`, which embeds a search's question; `IG_DESCRIPTION_API_URL` and the same token reach the description API,
which answers a node's summary (06 §9)."""

import logging
import sys

import httpx
import psycopg
import uvicorn
from ig_common import gateway, logs, settings
from ig_common.profiles import register
from ig_common.worker import Worker, serving
from pydantic import PositiveInt

from ig_navigation import api, layout

log = logging.getLogger("ig_navigation")
SUMMARY_TIMEOUT = 300.0  # seconds a summary's answer may be silent: a waiting stream says something every 15 s


class Settings(settings.Settings):
    database_url: settings.Secret  # the API's, as `navigation_reader`
    navigation_layout_database_url: settings.Secret  # the layout worker's, as `navigation`
    navigation_poll_seconds: settings.Seconds = 1.0
    navigation_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    navigation_http_port: settings.Port = 8084
    navigation_max_nodes: PositiveInt = 200  # at most, an answer (07 §9)
    navigation_max_edges: PositiveInt = 1000
    navigation_max_chars: PositiveInt = 20000  # of a reading
    navigation_statement_timeout: settings.Seconds = 5.0
    navigation_search_candidates: PositiveInt = 200  # of each list, dense and lexical (07 §7.3)
    navigation_search_deadline: settings.Seconds = 2.0  # for each gateway request of a search (07 §8)
    llm_gateway_url: str
    description_api_url: str
    service_token: settings.Secret


def main() -> None:
    config = settings.load(Settings)
    logs.configure("navigation")
    try:
        worker = Worker(config.navigation_layout_database_url, "navigation", {layout.JOB: layout.build_layout})
        register(worker.conn, "ig_navigation")
    except psycopg.Error:
        log.exception("the profile set could not be registered")
        sys.exit(1)
    worker.start(config.navigation_poll_seconds)
    app = api.create(
        config.database_url,
        config.navigation_max_nodes,
        config.navigation_max_edges,
        config.navigation_statement_timeout,
        gateway.client(
            config.llm_gateway_url, config.service_token, "navigation", timeout=config.navigation_search_deadline
        ),
        config.navigation_search_candidates,
        httpx.AsyncClient(
            base_url=config.description_api_url,
            headers={"Authorization": f"Bearer {config.service_token}", "X-Caller": "navigation"},
            timeout=httpx.Timeout(SUMMARY_TIMEOUT, connect=5.0),
        ),
        config.navigation_max_chars,
    )
    with serving(worker):
        uvicorn.run(app, host=config.navigation_http_host, port=config.navigation_http_port, log_config=None)


if __name__ == "__main__":
    main()
