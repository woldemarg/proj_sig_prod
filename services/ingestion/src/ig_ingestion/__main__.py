"""The ingestion process (02 §9; plan decision 11): `python -m ig_ingestion` serves the ingestion API on the main thread
and runs the worker on a daemon thread, which ends with the process: a step stopped part-way rolls back.

`IG_DATABASE_URL` connects as role `ingestion`; `IG_BLOB_STORE_URL` is a `file://` URL of the blob directory;
`IG_LLM_GATEWAY_URL` and `IG_SERVICE_TOKEN` reach the LLM gateway as caller `ingestion`. ponytail: one worker thread,
one job at a time (`IG_INGESTION_WORKER_CONCURRENCY` when one is not enough); one process runs both, and a flag that
runs either alone comes when a deployment splits them.
"""

import dataclasses
import logging
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import uvicorn
from ig_common import logs, settings
from ig_common.worker import Worker

from ig_ingestion import api, worker

log = logging.getLogger("ig_ingestion")


@dataclasses.dataclass(frozen=True)
class Settings:
    database_url: str
    blob_store_url: str
    llm_gateway_url: str
    service_token: str
    ingestion_max_upload_bytes: int = 16 * 2**20
    ingestion_allowed_media_types: str = "text/plain,text/markdown"
    ingestion_seal_max_chunks: int = 400  # 02 §7.3: the size of the prototype's batches
    ingestion_embed_request_texts: int = 32  # half the parity route's max_batch
    ingestion_embed_deadline_seconds: float = 120.0
    ingestion_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0 and publishes the port on loopback
    ingestion_http_port: int = 8081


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
    positive = (
        config.ingestion_max_upload_bytes,
        config.ingestion_seal_max_chunks,
        config.ingestion_embed_request_texts,
    )
    if min(positive) < 1 or config.ingestion_embed_deadline_seconds < 0 or not media_types:
        message = (
            "IG_INGESTION_MAX_UPLOAD_BYTES, IG_INGESTION_SEAL_MAX_CHUNKS and IG_INGESTION_EMBED_REQUEST_TEXTS are"
            " positive, IG_INGESTION_EMBED_DEADLINE_SECONDS not negative, the media types not empty"
        )
        raise settings.SettingsError(f"invalid configuration: {message}")
    logs.configure("ingestion")
    gateway = worker.gateway(config.llm_gateway_url, config.service_token)
    process = worker.handler(
        blobs, gateway, config.ingestion_embed_request_texts, config.ingestion_embed_deadline_seconds
    )
    try:  # a database out of reach at the start ends the process, so that it is restarted with a worker
        loop = Worker(config.database_url, "ingestion", {worker.JOB: process})
    except Exception:
        log.exception("the worker stopped")
        sys.exit(1)
    loop.start(1.0, after=worker.sweep)  # one job at a time; the sweep after each attempt to claim one
    app = api.create(
        config.database_url,
        blobs,
        config.ingestion_max_upload_bytes,
        media_types,
        config.ingestion_seal_max_chunks,
        worker.routes_ready(config.database_url, gateway),
    )
    uvicorn.run(app, host=config.ingestion_http_host, port=config.ingestion_http_port, log_config=None)
    loop.release()  # on SIGTERM the server returns; the job being run goes back to the queue (11 §9)


if __name__ == "__main__":
    main()
