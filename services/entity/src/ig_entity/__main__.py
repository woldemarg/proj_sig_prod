"""The entity process (03 §9; PL-28): `python -m ig_entity` registers the service's profile set (09 §3.1), loads the
one model its settings name and runs a sentence through it, then serves `/health`, `/ready` and `/metrics` on the main
thread and runs two workers on daemon threads: the extractor (`entity.extract`) and the resolver (`entity.resolve`), so
that a long extraction never holds a resolution back. When the server stops, the jobs being run go back to the queue
(11 §9). `IG_DATABASE_URL` connects as role `entity`.

The extractor holds the model of the extractor profile of the set that `IG_ENTITY_MODEL` names, by the profile's name
or its model's: `stub` by default, a real model where the `model` extra and the model's files are installed (03 §7.2).
"""

import logging
import sys
from typing import Annotated

import pydantic
import uvicorn
from fastapi import FastAPI
from ig_common import http, logs, settings
from ig_common.profiles import profile_set, register
from ig_common.worker import Worker, serving

from ig_entity import extract, resolve

log = logging.getLogger("ig_entity")
SCHEMA_VERSION = 20  # the last migration this release reads; `/ready` needs the database at it or beyond
CHECK = "A sentence that a worker's model reads before the worker starts."


class Settings(settings.Settings):
    database_url: settings.Secret
    entity_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0; no port is published
    entity_http_port: settings.Port = 8083
    entity_poll_seconds: settings.Seconds = 1.0
    entity_model: str = "stub"  # an extractor profile of the set, by its name or its `models.default` name
    entity_device: str = "cpu"  # or `cuda`: deployment configuration, never part of a profile (03 §3.1)
    entity_batch_size: Annotated[int, pydantic.Field(gt=0)] = 16  # texts a portion, and a remote server's in flight
    entity_extractor_url: settings.Secret = ""  # a GLiNER server's route: its model, not one loaded here (PL-120)
    entity_extractor_key: settings.Secret = ""  # the bearer token that server asks for; empty, none is sent (PL-210)


def held(config: Settings) -> extract.Models:
    """The model `entity_model` names, at the revisions the profile set pins, loaded here or served by the remote
    server `entity_extractor_url` names, once a sentence ran through it."""
    extractors = [p for p in profile_set("ig_entity") if p["kind"] == "extractor"]
    names = (
        p["config"] for p in extractors if config.entity_model in (p["name"], p["config"]["models"]["default"]["name"])
    )
    if (profile := next(names, None)) is None:
        raise ValueError(f"no extractor profile of this release is or uses {config.entity_model}")
    if (url := config.entity_extractor_url) and profile["models"]["default"]["name"] != "stub":
        predict: extract.Predict = extract.Remote(
            profile, url, config.entity_batch_size, key=config.entity_extractor_key
        )
    else:
        predict = extract.load(profile, config.entity_device, config.entity_batch_size)
    predict([CHECK], profile["labels"], profile["threshold"])
    return {extract.key(profile): predict}


def create(url: str) -> FastAPI:
    """Health and readiness on the database at `url`, connected as role `entity`."""
    pool = http.pool(url, size=2, wait=5.0)
    return http.create_app(
        "InsightGraph Entity", "1.0.0", ready=lambda: http.migrated(pool, SCHEMA_VERSION), metrics=lambda: "", pool=pool
    )


def main() -> None:
    """The model loaded, the profile set registered, the workers started, then the server; a model that does not load
    or a database out of reach at the start ends the process, so that it is restarted rather than serve without its
    workers. On SIGTERM the server returns and the jobs being run go back to the queue (11 §9)."""
    config = settings.load(Settings)
    logs.configure("entity")
    try:
        [predict] = (models := held(config)).values()
        handlers = {extract.JOB: extract.handler(models, config.entity_batch_size)}
        extractor = Worker(config.database_url, "entity", handlers)
        resolver = Worker(config.database_url, "entity", {resolve.JOB: resolve.resolve})
        register(extractor.conn, "ig_entity")
    except Exception:
        log.exception("the worker did not start")
        sys.exit(1)
    # a remote server is the extract worker's readiness: no claim while it is away (03 §9)
    extractor.start(config.entity_poll_seconds, ready=predict.ready if isinstance(predict, extract.Remote) else None)
    resolver.start(config.entity_poll_seconds)
    app = create(config.database_url)
    with serving(extractor, resolver):
        uvicorn.run(app, host=config.entity_http_host, port=config.entity_http_port, log_config=None)


if __name__ == "__main__":
    main()
