"""The ingestion process (02 §9; plan decision 11): `python -m ig_ingestion` serves the ingestion API on the main thread
and runs two workers on daemon threads, once it has registered the service's profile sets (09 §3.1: `profiles.json`,
the parity set; `live.json`, the `live`, `qwen3` and `gemini` embedding profiles, the `multilingual` chunking profile
and the `sentence` windows, 02 §3.2, §3.3): the documents' and the loads' (`ig_ingestion.loader.handler`, 02 §7.7), so
that documents are processed while a load still fetches. When the server stops, the jobs being run go back to the queue
(11 §9); a step stopped part-way rolls back.

`IG_DATABASE_URL` connects as role `ingestion`; `IG_BLOB_STORE_URL` is a `file://` URL of the blob directory;
`IG_LLM_GATEWAY_URL` and `IG_SERVICE_TOKEN` reach the LLM gateway as caller `ingestion`. A load fetches its titles
from `IG_INGESTION_SOURCE_URL` with the user agent `IG_INGESTION_SOURCE_USER_AGENT` (empty: the loader's own) and calls
the API it serves over the loopback. `IG_INGESTION_DEMONSTRATIONS` is the folder of the deployment's demonstrations,
which it only reads; unset, there are none. ponytail: one document worker thread, one job at a time
(`IG_INGESTION_WORKER_CONCURRENCY` when one is not enough); one process runs both, and a flag that runs either alone
comes when a deployment splits them.
"""

import functools
import logging
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Annotated

import httpx
import uvicorn
from ig_common import gateway, logs, settings
from ig_common.profiles import register
from ig_common.worker import Worker, serving
from pydantic import Field, PositiveInt

from ig_ingestion import api, demonstrations, loader, worker

log = logging.getLogger("ig_ingestion")


class Settings(settings.Settings):
    database_url: settings.Secret
    blob_store_url: str
    llm_gateway_url: str
    service_token: settings.Secret
    ingestion_max_upload_bytes: PositiveInt = 16 * 2**20
    ingestion_allowed_media_types: Annotated[str, Field(pattern=r"[^\s,]")] = "text/plain,text/markdown"
    ingestion_seal_max_chunks: PositiveInt = 400  # 02 §7.3: the size of the prototype's batches
    ingestion_embed_request_texts: PositiveInt = 32  # half the parity route's max_batch
    ingestion_embed_deadline_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 120.0
    ingestion_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    ingestion_http_port: settings.Port = 8081
    ingestion_source_url: str = loader.SOURCE
    ingestion_source_user_agent: str = ""  # a deployment names a contact there, as the source asks
    ingestion_demonstrations: Path | None = None  # the folder of the deployment's demonstrations (02 §7.7)


def directory(url: str) -> Path:
    """The local directory of a `file://` URL; any other URL stops the process (11 §4)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "file" or parts.netloc not in ("", "localhost"):
        raise settings.SettingsError("invalid configuration: IG_BLOB_STORE_URL is not a file:// URL of this host")
    return Path(urllib.request.url2pathname(parts.path))


def main() -> None:
    config = settings.load(Settings)
    blobs = directory(config.blob_store_url)
    media_types = {m.strip().lower() for m in config.ingestion_allowed_media_types.split(",") if m.strip()}
    logs.configure("ingestion")
    client = gateway.client(config.llm_gateway_url, config.service_token, "ingestion")
    routes = worker.RoutesReady(config.database_url, client)
    texts, deadline = config.ingestion_embed_request_texts, config.ingestion_embed_deadline_seconds
    max_chunks = config.ingestion_seal_max_chunks
    process = worker.handler(blobs, client, texts, deadline, routes, max_chunks)
    source = httpx.Client(headers={"User-Agent": config.ingestion_source_user_agent or loader.USER_AGENT}, timeout=60)
    own = httpx.Client(base_url=f"http://127.0.0.1:{config.ingestion_http_port}", headers=loader.IDENTITY, timeout=60)
    listening = loader.Listening(own)
    demos = config.ingestion_demonstrations
    records = functools.partial(demonstrations.records, demos)
    load = loader.handler(own, source, config.ingestion_source_url, listening, records=records)
    try:  # a database out of reach at the start ends the process, so that it is restarted with its workers
        loop = Worker(config.database_url, "ingestion", {worker.JOB: process})
        loads = Worker(config.database_url, "ingestion", {loader.JOB: load})
        register(loop.conn, "ig_ingestion")  # before the listener answers
    except Exception:
        log.exception("the worker stopped")
        sys.exit(1)
    # one job at a time, claimed only while the gateway serves the routes (02 §9); the sweep after each round
    loop.start(1.0, after=functools.partial(worker.sweep, max_chunks=max_chunks), ready=routes)
    # a load needs no route, only the listener it registers through: its documents wait for their own worker
    loads.start(1.0, ready=listening)
    app = api.create(
        config.database_url,
        blobs,
        config.ingestion_max_upload_bytes,
        media_types,
        max_chunks,
        routes,
        demos,
    )
    with serving(loop, loads):  # on SIGTERM the server returns; the jobs being run go back to the queue (11 §9)
        uvicorn.run(app, host=config.ingestion_http_host, port=config.ingestion_http_port, log_config=None)


if __name__ == "__main__":
    main()
