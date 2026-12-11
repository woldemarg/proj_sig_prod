"""The gate's live run (plan WP4.9, decisions 12, 16 and 20): Qwen3-Embedding-0.6B as an OpenAI-compatible embeddings
server on the host's GPU, made as the saved vectors were (float32, at most 1,024 tokens, unit length), from a local
copy of the model, offline:

    <the prototype's interpreter> tools/retrieval/embedder.py <model folder> <served.jsonl> [<address>]

It serves `POST /v1/embeddings` and `GET /health` on port 8090, the port of `deploy/compose/gateway.live.json`, at
127.0.0.1, where Docker Desktop forwards `host.docker.internal`. A Linux engine resolves that name to its bridge's
address, which is then the address to give. It appends every text it embeds, with its vector, to `served.jsonl`
(the M2 gate's record), loads the model only if the GPU has `FREE` bytes free, and embeds one request at a time.
`ig_llm_gateway.embedder` is this server in the gateway's package, without the record; this one leaves with the
host-run path (M-run R2.6).
"""

import importlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

FREE, PORT, BATCH = 4 * 2**30, 8090, 16


def main() -> int:
    folder, log, address = sys.argv[1], Path(sys.argv[2]), (sys.argv[3:] or ["127.0.0.1"])[0]
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    torch = importlib.import_module("torch")  # the prototype's interpreter has them; the workspace's has not
    transformers = importlib.import_module("sentence_transformers")
    free, _ = torch.cuda.mem_get_info()
    if free < FREE:
        sys.exit(f"{free / 2**30:.1f} GiB of GPU memory free, {FREE / 2**30:.0f} needed: stop")
    model = transformers.SentenceTransformer(folder, device="cuda", model_kwargs={"dtype": torch.float32})
    model.max_seq_length = 1024
    lock = threading.Lock()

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
            with lock:
                vectors = model.encode(texts, batch_size=BATCH, normalize_embeddings=True, convert_to_numpy=True)
                with log.open("a", encoding="utf-8") as served:
                    served.writelines(
                        json.dumps({"text": t, "vector": v.tolist()}) + "\n"
                        for t, v in zip(texts, vectors, strict=True)
                    )
            data = [{"object": "embedding", "index": i, "embedding": v.tolist()} for i, v in enumerate(vectors)]
            tokens = sum(len(text.split()) for text in texts)
            usage = {"prompt_tokens": tokens, "total_tokens": tokens}
            self.answer(200, {"object": "list", "model": body["model"], "data": data, "usage": usage})

        def log_message(self, *_: Any) -> None:  # the log is the served texts
            pass

    print(f"serving on {address}:{PORT}", flush=True)
    ThreadingHTTPServer((address, PORT), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
