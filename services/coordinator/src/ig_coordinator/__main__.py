"""The coordinator process (09 §10; plan decision 11): `python -m ig_coordinator`.

The operations API runs on the main thread and the scheduler loop on a daemon thread, which ends with the process: a
pass stopped part-way rolls back (09 §6). `IG_DATABASE_URL` connects as role `coordinator`. ponytail: one process runs
both; a flag that runs either alone comes when a deployment splits them.
"""

import threading

import uvicorn
from ig_common import logs, settings
from pydantic import PositiveFloat

from ig_coordinator import api, scheduler


class Settings(settings.Settings):
    database_url: str
    coordinator_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0 and publishes the port on loopback
    coordinator_http_port: int = 8080
    coordinator_poll_seconds: PositiveFloat = 1.0


def main() -> None:
    config = settings.load(Settings)
    logs.configure("coordinator")
    loop = (config.database_url, threading.Event(), config.coordinator_poll_seconds)
    threading.Thread(target=scheduler.run, args=loop, name="scheduler", daemon=True).start()
    app = api.create(config.database_url)
    uvicorn.run(app, host=config.coordinator_http_host, port=config.coordinator_http_port, log_config=None)


if __name__ == "__main__":
    main()
