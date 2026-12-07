"""The navigation process (07 §9): `python -m ig_navigation` serves the navigation API. `IG_DATABASE_URL` connects as
role `navigation`, which owns no table before the layouts (PL-34)."""

import uvicorn
from ig_common import logs, settings

from ig_navigation import api


class Settings(settings.Settings):
    database_url: str
    navigation_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0 and publishes the port on loopback
    navigation_http_port: settings.Port = 8084


def main() -> None:
    config = settings.load(Settings)
    logs.configure("navigation")
    app = api.create(config.database_url)
    uvicorn.run(app, host=config.navigation_http_host, port=config.navigation_http_port, log_config=None)


if __name__ == "__main__":
    main()
