"""The coordinator process (09 §10; plan decision 11): `python -m ig_coordinator`.

The operations API runs on the main thread and the scheduler loop on a daemon thread, which ends with the process: a
pass stopped part-way rolls back (09 §6). `IG_DATABASE_URL` connects as role `coordinator`. ponytail: one process runs
both; a flag that runs either alone comes when a deployment splits them. `IG_COORDINATOR_DEFAULT_PROFILES` names the
profile a corpus created without profiles binds, one `kind=name` pair per kind (09 §3.2; PL-98).
"""

import threading

import uvicorn
from ig_common import logs, settings

from ig_coordinator import api, scheduler


class Settings(settings.Settings):
    database_url: settings.Secret
    coordinator_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    coordinator_http_port: settings.Port = 8080
    coordinator_poll_seconds: settings.Seconds = 1.0
    coordinator_default_profiles: api.DefaultProfiles


def main() -> None:
    config = settings.load(Settings)
    logs.configure("coordinator")
    loop = (config.database_url, threading.Event(), config.coordinator_poll_seconds)
    threading.Thread(target=scheduler.run, args=loop, name="scheduler", daemon=True).start()
    app = api.create(config.database_url, config.coordinator_default_profiles)
    uvicorn.run(app, host=config.coordinator_http_host, port=config.coordinator_http_port, log_config=None)


if __name__ == "__main__":
    main()
