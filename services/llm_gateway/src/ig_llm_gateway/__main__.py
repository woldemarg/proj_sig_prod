"""The LLM gateway process (08 §9): `python -m ig_llm_gateway`. `IG_GATEWAY_CONFIG` names the routes file."""

import dataclasses
import os
from pathlib import Path

import uvicorn
from ig_common import logs, settings

from ig_llm_gateway import api


@dataclasses.dataclass(frozen=True)
class Settings:
    gateway_config: str
    gateway_max_body_bytes: int = 4 * 2**20
    gateway_log_level: str = "info"
    gateway_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0
    gateway_http_port: int = 8080


def main() -> None:
    config = settings.load(Settings)
    logs.configure("llm-gateway", config.gateway_log_level)
    app = api.create(api.load(Path(config.gateway_config)), os.environ, max_body_bytes=config.gateway_max_body_bytes)
    uvicorn.run(app, host=config.gateway_http_host, port=config.gateway_http_port, log_config=None)


if __name__ == "__main__":
    main()
