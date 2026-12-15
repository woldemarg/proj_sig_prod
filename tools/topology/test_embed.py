from collections.abc import Callable
from typing import Any

import httpx
import numpy as np
import pytest
from embed import TRIES, embed


def fake(dimensions: int, sent: list[dict[str, Any]]) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A `:predict` answer of one vector a text, the text's length in every place; `sent` keeps the requests."""

    def post(request: dict[str, Any]) -> dict[str, Any]:
        sent.append(request)
        return {
            "predictions": [
                {
                    "embeddings": {
                        "values": [len(i["content"]) + d for d in range(dimensions)],
                        "statistics": {"token_count": 1},
                    }
                }
                for i in request["instances"]
            ]
        }

    return post


def test_the_texts_go_in_batches_under_the_task_type_and_come_back_unit_in_order() -> None:
    texts = [f"text {i}" for i in range(70)]
    sent: list[dict[str, Any]] = []
    x = embed(texts, "CLUSTERING", 4, 32, fake(4, sent))
    assert [len(r["instances"]) for r in sent] == [32, 32, 6]
    assert sent[0]["instances"][0] == {"content": "text 0", "task_type": "CLUSTERING"}
    assert sent[2]["parameters"] == {"outputDimensionality": 4, "autoTruncate": False}
    np.testing.assert_allclose(np.linalg.norm(x, axis=1), 1)
    expected = np.array([[len(t) + d for d in range(4)] for t in texts], dtype=np.float64)
    np.testing.assert_allclose(x, expected / np.linalg.norm(expected, axis=1, keepdims=True))


def test_an_answer_of_another_dimension_or_count_stops_the_run() -> None:
    with pytest.raises(SystemExit, match="row 0"):
        embed(["a", "b"], "CLUSTERING", 4, 32, fake(3, []))

    def short(request: dict[str, Any]) -> dict[str, Any]:
        return fake(4, [])(request | {"instances": [i for i in request["instances"] if i["content"] != "d"]})

    with pytest.raises(SystemExit, match="row 2"):
        embed(["a", "b", "c", "d"], "CLUSTERING", 4, 2, short)


def refusing(status: int, times: int, sent: list[dict[str, Any]]) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A transport that refuses its first `times` requests with `status`, then answers as `fake`."""
    answer = fake(4, sent)

    def post(request: dict[str, Any]) -> dict[str, Any]:
        if len(sent) < times:
            sent.append(request)
            refusal = httpx.Response(status, request=httpx.Request("POST", "https://vertex.invalid"))
            raise httpx.HTTPStatusError("refused", request=refusal.request, response=refusal)
        return answer(request)

    return post


def test_a_request_refused_for_the_rate_is_sent_again_and_another_refusal_stops_the_run() -> None:
    sent: list[dict[str, Any]] = []
    waits: list[float] = []
    x = embed([f"text {i}" for i in range(40)], "CLUSTERING", 4, 32, refusing(429, 1, sent), waits.append)
    assert len(x) == 40 and len(sent) == 2 + 1 and waits == [1]  # two batches and one retry
    with pytest.raises(httpx.HTTPStatusError):
        embed(["a"], "CLUSTERING", 4, 32, refusing(400, 1, []), waits.append)
    with pytest.raises(httpx.HTTPStatusError):  # a refusal that lasts stops after TRIES requests
        embed(["a"], "CLUSTERING", 4, 32, refusing(503, TRIES, sent := []), waits.append)
    assert len(sent) == TRIES
