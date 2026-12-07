"""The navigation process (07 §9): `python -m ig_navigation` serves the navigation API. `IG_DATABASE_URL` connects as
role `navigation`, which owns no table before the layouts (PL-34); `IG_LLM_GATEWAY_URL` and `IG_SERVICE_TOKEN` reach
the LLM gateway as caller `navigation`, which embeds a search's question."""

import uvicorn
from ig_common import gateway, logs, settings
from pydantic import PositiveInt

from ig_navigation import api


class Settings(settings.Settings):
    database_url: settings.Secret
    navigation_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    navigation_http_port: settings.Port = 8084
    navigation_max_nodes: PositiveInt = 200  # at most, an answer (07 §9)
    navigation_max_edges: PositiveInt = 1000
    navigation_statement_timeout: settings.Seconds = 5.0
    navigation_search_candidates: PositiveInt = 200  # of each list, dense and lexical (07 §7.3)
    navigation_search_deadline: settings.Seconds = 2.0  # for each gateway request of a search (07 §8)
    llm_gateway_url: str
    service_token: settings.Secret


def main() -> None:
    config = settings.load(Settings)
    logs.configure("navigation")
    app = api.create(
        config.database_url,
        config.navigation_max_nodes,
        config.navigation_max_edges,
        config.navigation_statement_timeout,
        gateway.client(
            config.llm_gateway_url, config.service_token, "navigation", timeout=config.navigation_search_deadline
        ),
        config.navigation_search_candidates,
    )
    uvicorn.run(app, host=config.navigation_http_host, port=config.navigation_http_port, log_config=None)


if __name__ == "__main__":
    main()
