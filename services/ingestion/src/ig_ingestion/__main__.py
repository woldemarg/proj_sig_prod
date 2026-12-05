"""The ingestion process (02 §9): `python -m ig_ingestion` serves the ingestion API.

`IG_DATABASE_URL` connects as role `ingestion`; `IG_BLOB_STORE_URL` is a `file://` URL of the blob directory.
"""

import dataclasses
import urllib.parse
import urllib.request
from pathlib import Path

import uvicorn
from ig_common import logs, settings

from ig_ingestion import api


@dataclasses.dataclass(frozen=True)
class Settings:
    database_url: str
    blob_store_url: str
    ingestion_max_upload_bytes: int = 16 * 2**20
    ingestion_allowed_media_types: str = "text/plain,text/markdown"
    ingestion_seal_max_chunks: int = 400  # 02 §7.3: the size of the prototype's batches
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
    if min(config.ingestion_max_upload_bytes, config.ingestion_seal_max_chunks) < 1 or not media_types:
        message = (
            "IG_INGESTION_MAX_UPLOAD_BYTES and IG_INGESTION_SEAL_MAX_CHUNKS are positive, the media types not empty"
        )
        raise settings.SettingsError(f"invalid configuration: {message}")
    logs.configure("ingestion")
    app = api.create(
        config.database_url, blobs, config.ingestion_max_upload_bytes, media_types, config.ingestion_seal_max_chunks
    )
    uvicorn.run(app, host=config.ingestion_http_host, port=config.ingestion_http_port, log_config=None)


if __name__ == "__main__":
    main()
