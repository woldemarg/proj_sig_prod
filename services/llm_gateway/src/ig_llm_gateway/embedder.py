"""The single node's embeddings server (08 §9, PL-96): `python -m ig_llm_gateway.embedder`, behind the `local` extra.

The live runs' Qwen3 server (PL-64), moved from the host unchanged in what decides a vector: the model in a local folder
(`IG_EMBEDDER_MODEL_DIR`), the same library and call, float32, at most `MAX_TOKENS` tokens, unit length. It serves the
OpenAI-compatible `POST /v1/embeddings` and `GET /health` on port `PORT` of `IG_EMBEDDER_HTTP_HOST` (`0.0.0.0` in a
container), and only once its model is loaded; it never downloads one. On a GPU
(`IG_EMBEDDER_DEVICE`) it loads only when the device has `FREE` bytes free, its share of the card (11 §8), and refuses
with the numbers otherwise. It embeds one request at a time and gives the allocator's cache back after a request when
no other waits, so the extractor does not meet a card held by an idle cache. A request it cannot embed is answered
500, a backend's failure (08 §7), never a dropped connection, which the gateway reads as the backend away.
"""

import importlib
import json
import logging
import os
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from ig_common import logs, settings

FREE, PORT, BATCH, MAX_TOKENS = 3 * 2**30, 8090, 16, 1024
log = logging.getLogger("ig_llm_gateway.embedder")


class Settings(settings.Settings):
    embedder_model_dir: str
    embedder_device: str = "cuda"
    embedder_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0, or the gateway cannot reach it


class Embedder:
    """`model.encode` one request at a time; `release` after a request that no other waits behind."""

    def __init__(self, model: Any, release: Callable[[], None]) -> None:
        self.model, self.release = model, release
        self.lock, self.guard, self.waiting = threading.Lock(), threading.Lock(), 0

    def __call__(self, texts: list[str]) -> list[list[float]]:
        with self.guard:
            self.waiting += 1
        with self.lock:
            with self.guard:
                self.waiting -= 1
            try:
                vectors = self.model.encode(texts, batch_size=BATCH, normalize_embeddings=True, convert_to_numpy=True)
            finally:  # a request that failed gives its memory back too
                with self.guard:
                    idle = self.waiting == 0
                if idle:
                    self.release()
        return list(vectors.tolist())


def load(folder: str, device: str) -> Embedder:
    """The model on `device`, from the folder only (never a download); on a GPU only when `FREE` bytes are free."""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # a folder that is not one would read as a hub id
    torch = importlib.import_module("torch")  # the `local` extra's; no other image has it
    gpu = device.startswith("cuda")
    try:
        free = torch.cuda.mem_get_info(device)[0] if gpu else FREE
    except RuntimeError as unusable:  # no card, or a driver the locked build cannot use
        raise SystemExit(f"{device} cannot be used: {unusable}") from None
    if free < FREE:
        raise SystemExit(f"{free // 2**20} MiB of {device}'s memory free, {FREE // 2**20} MiB needed")  # never equal
    sentence_transformers = importlib.import_module("sentence_transformers")
    model = sentence_transformers.SentenceTransformer(folder, device=device, model_kwargs={"dtype": torch.float32})
    model.max_seq_length = MAX_TOKENS
    return Embedder(model, torch.cuda.empty_cache if gpu else lambda: None)


def server(embed: Callable[[list[str]], list[list[float]]], host: str, port: int = PORT) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"  # the gateway keeps its connections: a new one per text can stall past 2 s

        def answer(self, status: int, body: dict[str, Any]) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            self.answer(*((200, {"status": "ok"}) if self.path == "/health" else (404, {})))

        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
            try:
                vectors = embed(texts)
            except Exception as failure:  # a backend's failure, which spends the caller's try, not a backend away
                log.error("embedding failed: %s", type(failure).__name__)  # its message may quote the text
                self.answer(500, {"error": {"type": "server_error", "message": type(failure).__name__}})
                return
            data = [{"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)]
            tokens = sum(len(text.split()) for text in texts)
            usage = {"prompt_tokens": tokens, "total_tokens": tokens}
            self.answer(200, {"object": "list", "model": body["model"], "data": data, "usage": usage})

        def log_message(self, *_: Any) -> None:  # no line per request: a request's texts are corpus text
            pass

    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    config = settings.load(Settings)
    logs.configure("embeddings")
    logging.getLogger("sentence_transformers").setLevel(logging.WARNING)  # at INFO it draws a bar per request
    embed = load(config.embedder_model_dir, config.embedder_device)
    log.info("serving on port %d", PORT)
    server(embed, config.embedder_http_host).serve_forever()


if __name__ == "__main__":
    main()
