"""The datasets service, `python -m ig_datasets`: the API, and a thread for each of its queues, in one process.

IG_API_TOKEN                the stack's token of a role that registers and seals, `operator` (required)
IG_DATASETS_DIR             the datasets' folder, made if it is missing (required)
IG_DATASETS_API_URL         the stack's proxy, http://127.0.0.1:8080
IG_DATASETS_HTTP_HOST       127.0.0.1
IG_DATASETS_HTTP_PORT       8087
IG_DATASETS_MAX_FILE_BYTES  209715200 (200 MiB)
IG_DATASETS_VLM_MODEL       a vision model of Ollama's, as `ollama list` names it; none: OCR reads the scanned pages
IG_DATASETS_OLLAMA_URL      Ollama's address, this machine's own when it is not set
"""

import functools
import json
import logging
import os
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
import uvicorn
from pydantic import BaseModel, Field, PositiveInt, ValidationError

from ig_datasets import api, parsing, sending, worker
from ig_datasets.store import Datasets


class Settings(BaseModel):
    """Each field is read from `IG_` + its upper-cased name."""

    api_token: str
    datasets_dir: Path
    datasets_api_url: str = "http://127.0.0.1:8080"
    datasets_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, behind the proxy
    datasets_http_port: Annotated[int, Field(ge=1, le=65535)] = 8087
    datasets_max_file_bytes: PositiveInt = 200 * 2**20
    datasets_vlm_model: str | None = None
    datasets_ollama_url: str | None = None


def load() -> Settings:
    """The settings; one that is missing or invalid ends the process, named without its value."""
    given = {name: os.environ.get(f"IG_{name.upper()}", "").strip() for name in Settings.model_fields}
    try:
        return Settings.model_validate({name: value for name, value in given.items() if value})
    except ValidationError as invalid:
        problems = [f"IG_{str(error['loc'][0]).upper()}: {error['msg']}" for error in invalid.errors()]
        sys.exit("invalid configuration: " + "; ".join(problems))


class JsonLines(logging.Formatter):
    """A JSON object a line, with the field names of the stack's other services."""

    def format(self, record: logging.LogRecord) -> str:
        line = {
            "@timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "log.level": record.levelname.lower(),
            "log.logger": record.name,
            "service.name": "datasets",
            "message": record.getMessage(),
        }
        if correlation_id := getattr(record, "correlation_id", None):
            line["correlation_id"] = correlation_id
        if record.exc_info:
            line["error.stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


def main() -> None:
    settings = load()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLines())
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    logging.getLogger("httpx").setLevel(logging.WARNING)  # a line a request
    settings.datasets_dir.mkdir(parents=True, exist_ok=True)
    datasets = Datasets(settings.datasets_dir)
    stack = httpx.Client(
        base_url=settings.datasets_api_url, headers={"Authorization": f"Bearer {settings.api_token}"}, timeout=60
    )
    model, url = settings.datasets_vlm_model, settings.datasets_ollama_url
    parse = functools.partial(parsing.parse, vlm=parsing.Vlm(model, url) if model else None)
    stop = threading.Event()
    for step in (functools.partial(worker.step, datasets, parse), functools.partial(sending.step, datasets, stack)):
        threading.Thread(target=worker.run, args=(step, stop), daemon=True).start()
    app = api.create(datasets, settings.datasets_max_file_bytes)
    try:
        uvicorn.run(app, host=settings.datasets_http_host, port=settings.datasets_http_port, log_config=None)
    finally:
        stop.set()


if __name__ == "__main__":
    main()
