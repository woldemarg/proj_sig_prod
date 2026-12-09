"""The LLM gateway process (08 §9): `python -m ig_llm_gateway`. `IG_GATEWAY_CONFIG` names the routes file."""

import os
from pathlib import Path
from typing import Literal

import uvicorn
from ig_common import logs, settings
from pydantic import PositiveInt

from ig_llm_gateway import api


class Settings(settings.Settings):
    gateway_config: str
    gateway_max_body_bytes: PositiveInt = 4 * 2**20
    gateway_log_level: Literal["debug", "info", "warning", "error"] = "info"
    gateway_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0


def main() -> None:
    config = settings.load(Settings)
    logs.configure("llm-gateway", config.gateway_log_level)
    routes = api.load(Path(config.gateway_config), os.environ)
    app = api.create(routes, os.environ, max_body_bytes=config.gateway_max_body_bytes)
    uvicorn.run(app, host=config.gateway_http_host, port=8080, log_config=None)


if __name__ == "__main__":
    main()
