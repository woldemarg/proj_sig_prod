"""The coordinator process (09 §10; plan decision 11): `python -m ig_coordinator`.

The operations API runs on the main thread and the scheduler loop on another; the process stops both. `IG_DATABASE_URL`
connects as role `coordinator`. ponytail: one process runs both; a flag that runs either alone comes when a deployment
splits them.
"""

import dataclasses
import threading

import uvicorn
from ig_common import logs, settings

from ig_coordinator import api, scheduler


@dataclasses.dataclass(frozen=True)
class Settings:
    database_url: str
    coordinator_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0 and publishes the port on loopback
    coordinator_http_port: int = 8080
    coordinator_poll_seconds: float = 1.0


def main() -> None:
    config = settings.load(Settings)
    logs.configure("coordinator")
    stop = threading.Event()
    loop = threading.Thread(
        target=scheduler.run, args=(config.database_url, stop, config.coordinator_poll_seconds), name="scheduler"
    )
    loop.start()
    try:
        app = api.create(config.database_url)
        uvicorn.run(app, host=config.coordinator_http_host, port=config.coordinator_http_port, log_config=None)
    finally:
        stop.set()
        loop.join()


if __name__ == "__main__":
    main()
