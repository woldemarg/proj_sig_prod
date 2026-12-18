"""The paid arm of the topology experiments (`docs/plans/gemini-topology-experiments.md`, family M): a corpus's chunk
texts embedded again by the Gemini route's model under another task type, at the route's dimension, into a vectors
file of the same rows.

    embed.py <texts> <source> <out> [--task CLUSTERING]

`<texts>` is the `.texts.json` file `topology.py export --texts` wrote beside `<source>`; `<out>` is `<source>` with
its vectors replaced. The route (model, dimension, batch size, address) is `deploy/compose/gateway.gemini.json`'s
`embedding_gemini`, its address filled from `IG_VERTEX_PROJECT` and `IG_VERTEX_LOCATION`, the token from the
credentials file `IG_VERTEX_CREDENTIALS` names. A request per batch of the route's size; every request is paid, so it
runs only on the owner's word, on public texts.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from geometry import unit
from ig_llm_gateway import vertex

ROUTES = Path(__file__).resolve().parents[2] / "deploy" / "compose" / "gateway.gemini.json"
ROUTE = "embedding_gemini"
TRIES = 5  # a request refused for the rate or by a server error is sent again, after 1, 2, 4 and 8 seconds
RETRIED = {429, 500, 502, 503, 504}


def body(texts: list[str], task: str, dimensions: int) -> dict[str, Any]:
    """A `:predict` request as the gateway's backend sends it, with `task` as every instance's task type."""
    return {
        "instances": [{"content": text, "task_type": task} for text in texts],
        "parameters": {"outputDimensionality": dimensions, "autoTruncate": False},
    }


def sent(
    post: Callable[[dict[str, Any]], dict[str, Any]], request: dict[str, Any], wait: Callable[[float], None]
) -> dict[str, Any]:
    """The answer to `request`, sent up to `TRIES` times while it is refused for the rate, by a server error or by
    the network; any other refusal stops the run at once."""
    for attempt in range(TRIES):
        try:
            return post(request)
        except (httpx.HTTPStatusError, httpx.TransportError) as error:
            final = attempt == TRIES - 1
            if final or (isinstance(error, httpx.HTTPStatusError) and error.response.status_code not in RETRIED):
                raise
            wait(2**attempt)
    raise AssertionError("unreachable")


def embed(
    texts: list[str],
    task: str,
    dimensions: int,
    batch: int,
    post: Callable[[dict[str, Any]], dict[str, Any]],
    wait: Callable[[float], None] = time.sleep,
) -> np.ndarray:
    """The texts' unit vectors in input order, `batch` per request; a vector of another dimension stops the run."""
    rows: list[list[float]] = []
    for start in range(0, len(texts), batch):
        vectors, _ = vertex.parsed(sent(post, body(texts[start : start + batch], task, dimensions), wait))
        if len(vectors) != len(texts[start : start + batch]) or any(len(v) != dimensions for v in vectors):
            raise SystemExit(
                f"the answer to the request at row {start} is not one {dimensions}-dimension vector a text"
            )
        rows += vectors
    return unit(np.array(rows, dtype=np.float64))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("texts", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--task", default="CLUSTERING")
    args = parser.parse_args()
    config = json.loads(ROUTES.read_text(encoding="utf-8"))
    route = config["routes"][ROUTE]
    texts = json.loads(args.texts.read_text(encoding="utf-8"))
    with np.load(args.source) as loaded:
        source = dict(loaded)
    if source["x"].shape != (len(texts), route["dimensions"]):
        parser.error(f"the source holds {source['x'].shape}, not {len(texts)} rows of {route['dimensions']} dimensions")
    address = os.path.expandvars(config["backends"][route["backend"]]["base_url"])
    token = vertex.Token(os.environ["IG_VERTEX_CREDENTIALS"])
    with httpx.Client(timeout=route["timeouts"]["read"]) as client:

        def post(request: dict[str, Any]) -> dict[str, Any]:
            headers = asyncio.run(token.headers(route["backend"]))
            answer = client.post(f"{address}/{route['model']}:predict", json=request, headers=headers)
            answer.raise_for_status()
            return dict(answer.json())

        x = embed(texts, args.task, route["dimensions"], route["max_batch"], post)
    source["x"] = x
    np.savez_compressed(args.out, **source)
    return 0


if __name__ == "__main__":
    sys.exit(main())
