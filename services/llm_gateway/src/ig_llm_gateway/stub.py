"""A deterministic model server for `dev` and `ci` (11 §3): `python -m ig_llm_gateway.stub`.

It answers the OpenAI-compatible `POST /v1/embeddings` for any model with, for each text, a unit vector seeded by the
text, of the parity route's 384 dimensions. It is no model: equal texts get equal vectors, and nothing else holds.
With `IG_STUB_REPLAY`, a file of one model's recorded vectors by text (`tools/retrieval/harness.py replay`), it answers
that model's requests with them; a text the file lacks, as the gateway's start-up probe, gets a seeded vector of their
dimension.

It also answers the Anthropic Messages API's `POST /v1/messages`, the chat routes' provider in `dev` and `ci` (08 §9):
a sentence that counts the words it read, a token being a word, cut by `max_tokens`. A model name switches it, for the
gateway's tests (08 §10): `think` leads with a thinking block of `THINKING` tokens, `refuse` declines, `empty` answers
no text, `slow` answers after two seconds, `shapeless` answers JSON without a message's fields, `plain` answers text
that is no JSON, and `error:<status>:<type>[:<error code>]` answers that provider error. `app.state.asked` holds the
bodies of its latest Messages requests.
"""

import asyncio
import hashlib
import json
import math
import random
from collections import deque
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from ig_common import logs, settings

THINKING = 5  # the tokens of the `think` model's thinking block, which count toward `max_tokens`


def vector(text: str, dimensions: int) -> list[float]:
    rng = random.Random(hashlib.sha256(text.encode()).digest())
    values = [rng.gauss(0.0, 1.0) for _ in range(dimensions)]
    norm = math.hypot(*values)
    return [value / norm for value in values]


def message(body: dict[str, Any]) -> dict[str, Any] | Response:
    """The Messages API's answer to `body`, as the module docstring describes it."""
    model, cap = body["model"], body["max_tokens"]
    if model == "shapeless":
        return JSONResponse({"type": "message"})
    if model == "plain":
        return PlainTextResponse("An answer.")
    if model.startswith("error:"):
        _, status, kind, *code = model.split(":")
        error = {"type": kind, "message": "the stub's error"} | ({"details": {"error_code": code[0]}} if code else {})
        retry = {"Retry-After": "7"} if status == "429" else None
        return JSONResponse({"type": "error", "error": error}, status_code=int(status), headers=retry)
    read = " ".join([body.get("system") or ""] + [m["content"] for m in body["messages"]]).split()
    content: list[dict[str, Any]] = []
    thought = min(THINKING, cap) if model == "think" else 0
    if thought:
        content.append({"type": "thinking", "thinking": "", "signature": "stub"})
    reply = [] if model in ("refuse", "empty") else f"An answer to {len(read)} words.".split()
    kept = reply[: cap - thought]
    if kept:
        content.append({"type": "text", "text": " ".join(kept)})
    stop = "refusal" if model == "refuse" else "max_tokens" if len(kept) < len(reply) or thought == cap else "end_turn"
    return {
        "id": "msg_" + hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16],
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": len(read),
            "output_tokens": thought + len(kept),
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }


def create(dimensions: int, replay: Path | None = None) -> FastAPI:
    app = FastAPI(title="Model stub")
    app.state.asked = deque(maxlen=100)  # a stub in a stack runs for long
    replayed, recorded = None, {}
    if replay:
        loaded = json.loads(replay.read_text(encoding="utf-8"))
        replayed, recorded = loaded["model"], loaded["vectors"]

    def embedding(text: str, model: str) -> list[float]:
        if model != replayed:
            return vector(text, dimensions)
        return recorded.get(text) or vector(text, len(next(iter(recorded.values()))))

    @app.post("/v1/embeddings")
    def embeddings(body: dict[str, Any]) -> dict[str, Any]:
        texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
        data = [
            {"object": "embedding", "index": i, "embedding": embedding(text, body["model"])}
            for i, text in enumerate(texts)
        ]
        words = sum(len(text.split()) for text in texts)
        return {
            "object": "list",
            "model": body["model"],
            "data": data,
            "usage": {"prompt_tokens": words, "total_tokens": words},
        }

    @app.post("/v1/messages", response_model=None)
    async def messages(request: Request) -> dict[str, Any] | Response:
        body = await request.json()
        app.state.asked.append(body)
        if body["model"] == "slow":
            await asyncio.sleep(2)
        return message(body)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


class Settings(settings.Settings):
    stub_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0
    stub_replay: Path | None = None


def main() -> None:
    config = settings.load(Settings)
    logs.configure("embedding-stub")
    uvicorn.run(
        create(384, config.stub_replay), host=config.stub_http_host, port=8000, log_config=None
    )  # the parity route's dimension


if __name__ == "__main__":
    main()
