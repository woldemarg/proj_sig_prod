"""A deterministic embedding model server for `dev` and `ci` (11 §3): `python -m ig_llm_gateway.stub`.

It answers the OpenAI-compatible `POST /v1/embeddings` for any model with, for each text, a unit vector seeded by the
text, of the parity route's 384 dimensions. It is no model: equal texts get equal vectors, and nothing else holds.
"""

import hashlib
import math
import random
from typing import Any

import uvicorn
from fastapi import FastAPI
from ig_common import logs, settings


def vector(text: str, dimensions: int) -> list[float]:
    rng = random.Random(hashlib.sha256(text.encode()).digest())
    values = [rng.gauss(0.0, 1.0) for _ in range(dimensions)]
    norm = math.hypot(*values)
    return [value / norm for value in values]


def create(dimensions: int) -> FastAPI:
    app = FastAPI(title="Embedding stub")

    @app.post("/v1/embeddings")
    def embeddings(body: dict[str, Any]) -> dict[str, Any]:
        texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
        data = [
            {"object": "embedding", "index": i, "embedding": vector(text, dimensions)} for i, text in enumerate(texts)
        ]
        words = sum(len(text.split()) for text in texts)
        return {
            "object": "list",
            "model": body["model"],
            "data": data,
            "usage": {"prompt_tokens": words, "total_tokens": words},
        }

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


class Settings(settings.Settings):
    stub_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0


def main() -> None:
    config = settings.load(Settings)
    logs.configure("embedding-stub")
    uvicorn.run(create(384), host=config.stub_http_host, port=8000, log_config=None)  # the parity route's dimension


if __name__ == "__main__":
    main()
