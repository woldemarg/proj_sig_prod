import json
import os
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from ig_llm_gateway import embedder


class Model:
    """A stand-in for the library's model: a text's vector is its length and its first character's code."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.running = 0
        self.overlapped = False
        self.hold = threading.Event()
        self.hold.set()

    def encode(self, texts: list[str], **kwargs: Any) -> np.ndarray:
        self.running += 1
        self.overlapped |= self.running > 1
        self.calls.append(kwargs)
        self.hold.wait(5)
        self.running -= 1
        if "fail" in texts:
            raise RuntimeError("out of memory near the text 'fail'")
        return np.array([[len(t), ord(t[0])] for t in texts], dtype=np.float32)


Served = tuple[str, Model, list[int], embedder.Embedder]


@pytest.fixture
def served() -> Iterator[Served]:
    model, released = Model(), []
    embed = embedder.Embedder(model, lambda: released.append(1))
    httpd = embedder.server(embed, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", model, released, embed
    httpd.shutdown()


def until(condition: Any) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def post(url: str, texts: str | list[str]) -> tuple[int, dict[str, Any]]:
    body = json.dumps({"model": "m", "input": texts}).encode()
    request = urllib.request.Request(url + "/v1/embeddings", body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as refused:
        return refused.code, json.loads(refused.read())


def test_the_answer_has_the_embeddings_shape_in_the_batchs_order(served: Served) -> None:
    url, model, _, _ = served
    status, body = post(url, ["ab", "c", "def"])
    assert status == 200
    assert (body["object"], body["model"], body["usage"]) == ("list", "m", {"prompt_tokens": 3, "total_tokens": 3})
    assert [(d["object"], d["index"], d["embedding"]) for d in body["data"]] == [
        ("embedding", 0, [2.0, 97.0]),
        ("embedding", 1, [1.0, 99.0]),
        ("embedding", 2, [3.0, 100.0]),
    ]
    assert post(url, "xy")[1]["data"][0]["embedding"] == [2.0, 120.0]  # one text as a string
    assert model.calls[0] == {
        "batch_size": embedder.BATCH,
        "normalize_embeddings": True,
        "convert_to_numpy": True,
    }  # the host server's call (PL-64)


def test_one_request_at_a_time_and_the_cache_released_when_none_waits(
    served: Served,
) -> None:
    url, model, released, embed = served
    model.hold.clear()
    first = threading.Thread(target=post, args=(url, ["a"]))
    second = threading.Thread(target=post, args=(url, ["b"]))
    first.start()
    until(lambda: model.running == 1)
    second.start()
    until(lambda: embed.waiting == 1)  # the second request waits behind the first
    model.hold.set()
    first.join(5)
    second.join(5)
    assert (len(model.calls), model.overlapped) == (2, False)
    assert len(released) == 1  # after the second only: the first had another waiting behind it
    post(url, ["c"])
    assert len(released) == 2


def test_a_text_it_cannot_embed_is_a_backends_failure_without_the_text(
    served: Served, caplog: pytest.LogCaptureFixture
) -> None:
    url, _, released, _ = served
    assert post(url, ["ok", "fail"]) == (500, {"error": {"type": "server_error", "message": "RuntimeError"}})
    assert "fail'" not in caplog.text
    assert released == [1]  # a request that failed gives its memory back too
    assert post(url, ["ok"])[0] == 200  # the server still serves


def test_health_answers(served: Served) -> None:
    url, _, _, _ = served
    with urllib.request.urlopen(url + "/health", timeout=5) as answer:
        assert json.loads(answer.read()) == {"status": "ok"}


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """`torch` and `sentence_transformers` as the `local` extra would give them, on a card with `free` bytes free."""
    seen: dict[str, Any] = {"free": 8 * 2**30}
    cuda = types.SimpleNamespace(mem_get_info=lambda device: (seen["free"], 8 * 2**30), empty_cache=lambda: None)
    torch = types.SimpleNamespace(cuda=cuda, float32="float32")

    class SentenceTransformer:
        def __init__(self, folder: str, device: str, model_kwargs: dict[str, Any]) -> None:
            seen.update(
                folder=folder, device=device, model_kwargs=model_kwargs, offline=os.environ.get("HF_HUB_OFFLINE")
            )

    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=SentenceTransformer)
    )
    return seen


def test_the_model_loads_in_float32_with_the_host_servers_length_and_never_downloads(
    library: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    embed = embedder.load("/models/qwen", "cuda")
    assert library["offline"] == "1"  # a folder that is not one is never read as a hub id to fetch
    assert (library["folder"], library["device"], library["model_kwargs"]) == (
        "/models/qwen",
        "cuda",
        {"dtype": "float32"},
    )
    assert embed.model.max_seq_length == embedder.MAX_TOKENS == 1024
    assert embed.release is sys.modules["torch"].cuda.empty_cache


def test_a_card_below_its_share_is_refused_with_the_numbers(library: dict[str, Any]) -> None:
    for free, said in [(2 * 2**30, 2048), (embedder.FREE - 1, 3071)]:  # a byte short still reads as short
        library["free"] = free
        with pytest.raises(SystemExit, match=f"{said} MiB of cuda's memory free, 3072 MiB needed"):
            embedder.load("/models/qwen", "cuda")
    assert "folder" not in library  # nothing loaded
    embedder.load("/models/qwen", "cpu")  # no card, no check


def test_a_card_the_build_cannot_use_is_refused_with_a_message(library: dict[str, Any]) -> None:
    def unusable(device: str) -> tuple[int, int]:
        raise RuntimeError("no driver found")

    sys.modules["torch"].cuda.mem_get_info = unusable
    with pytest.raises(SystemExit, match="cuda cannot be used: no driver found"):
        embedder.load("/models/qwen", "cuda")
    assert "folder" not in library
