"""The navigation process (07 §9): `python -m ig_navigation` serves the navigation API. `IG_DATABASE_URL` connects as
role `navigation`, which owns no table before the layouts (PL-34)."""

import uvicorn
from ig_common import logs, settings
from pydantic import PositiveInt

from ig_navigation import api


class Settings(settings.Settings):
    database_url: str
    navigation_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0 and publishes the port on loopback
    navigation_http_port: settings.Port = 8084
    navigation_max_nodes: PositiveInt = 200  # at most, an answer (07 §9)
    navigation_max_edges: PositiveInt = 1000
    navigation_statement_timeout: settings.Seconds = 5.0


def main() -> None:
    config = settings.load(Settings)
    logs.configure("navigation")
    app = api.create(
        config.database_url,
        config.navigation_max_nodes,
        config.navigation_max_edges,
        config.navigation_statement_timeout,
    )
    uvicorn.run(app, host=config.navigation_http_host, port=config.navigation_http_port, log_config=None)


if __name__ == "__main__":
    main()
