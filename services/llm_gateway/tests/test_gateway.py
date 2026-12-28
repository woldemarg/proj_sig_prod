"""The LLM gateway's embeddings (08 §10: unit, security and integration rows for embeddings; acceptance criteria 1, 2,
3, 5 and 6), against a provider played by `httpx.MockTransport`."""

import asyncio
import concurrent.futures
import contextlib
import datetime
import inspect
import itertools
import json
import logging
import math
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import google.auth.exceptions
import google.oauth2.credentials
import httpx
import pydantic
import pytest
from fastapi.testclient import TestClient
from ig_llm_gateway import api, stub

ENVIRON = {"IG_TOKEN_INGESTION": "t-ingestion", "IG_TOKEN_NAVIGATION": "t-navigation", "IG_KEY_UPSTREAM": "k"}
ENVIRON |= {"IG_HOSTS": "one"}
AS_INGESTION = {"Authorization": "Bearer t-ingestion", "X-Caller": "ingestion"}
REQUEST = {"model": "emb", "input": ["a", "b"], "input_type": "query"}


def config(**route: Any) -> dict[str, Any]:
    """A routes file (08 §3.1): route `emb` on backend `upstream`, for `ingestion`; `route` overrides its fields."""
    return {
        "backends": {
            "upstream": {
                "type": "openai",
                "base_url": "http://upstream/v1",
                "key_variable": "IG_KEY_UPSTREAM",
                "hosts_variable": "IG_HOSTS",  # a chat's alone: no embeddings request names them
            }
        },
        "callers": {"ingestion": "IG_TOKEN_INGESTION", "navigation": "IG_TOKEN_NAVIGATION"},
        "routes": {
            "emb": {
                "capability": "embeddings",
                "backend": "upstream",
                "model": "m",
                "timeouts": {"connect": 1, "read": 1, "write": 1, "pool": 1},
                "max_concurrency": 2,
                "dimensions": 3,
                "normalize": True,
                "query_prefix": "q: ",
                "passage_prefix": "p: ",
                "max_batch": 4,
                "callers": ["ingestion"],
            }
            | route
        },
    }


def answer(request: httpx.Request) -> httpx.Response:
    """A provider's answer: input i gets 1 at position i and 2 elsewhere, listed in reverse order."""
    texts = json.loads(request.content)["input"]
    data = [{"index": i, "embedding": [1.0 if j == i else 2.0 for j in range(3)]} for i in range(len(texts))]
    return httpx.Response(
        200, json={"data": data[::-1], "model": "m-1", "usage": {"prompt_tokens": 7, "total_tokens": 7}}
    )


def answering(**fields: Any) -> Callable[[httpx.Request], httpx.Response]:
    """`answer`, with these fields of its body replaced."""
    return lambda request: httpx.Response(200, json=answer(request).json() | fields)


@contextlib.contextmanager
def gateway(
    respond: Callable[[httpx.Request], Any] = answer, **route: Any
) -> Iterator[tuple[TestClient, list[httpx.Request]]]:
    """The gateway started on `config(**route)`, its provider answering with `respond`; the requests the provider
    received after the start-up probe."""
    calls: list[httpx.Request] = []

    async def provider(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        result = respond(request)
        return await result if inspect.isawaitable(result) else result

    app = api.create(api.Config.model_validate(config(**route)), ENVIRON, 4096, httpx.MockTransport(provider))
    with TestClient(app) as client:
        calls.clear()
        yield client, calls


def error(response: httpx.Response) -> tuple[int, str, bool]:
    body = response.json()["error"]
    return response.status_code, body["code"], body["retryable"]


def test_an_embedding_request_gets_unit_vectors_in_input_order_from_one_prefixed_upstream_request(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    trace = {
        "X-Correlation-Id": "0b7f5b8e-3c1a-4c55-9c39-4a1fd1a5e1a2",
        "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
    }
    with gateway() as (client, calls):
        response = client.post("/v1/embeddings", headers=AS_INGESTION | trace, json=REQUEST)
    assert response.status_code == 200
    assert [json.loads(call.content) for call in calls] == [{"model": "m", "input": ["q: a", "q: b"]}]
    assert calls[0].headers["Authorization"] == "Bearer k"
    assert {name: calls[0].headers[name] for name in trace} == trace  # propagated upstream (GW-12)
    [line] = [record for record in caplog.records if record.getMessage().startswith("embeddings ")]
    assert "provider=upstream model=m-1 outcome=ok" in line.getMessage()  # the model that answered
    assert (line.correlation_id, line.trace_id) == (trace["X-Correlation-Id"], "4bf92f3577b34da6a3ce929d0e0e4736")
    body = response.json()
    assert [item["index"] for item in body["data"]] == [0, 1]
    assert body["data"][0]["embedding"] == pytest.approx([1 / 3, 2 / 3, 2 / 3])
    assert body["data"][1]["embedding"] == pytest.approx([2 / 3, 1 / 3, 2 / 3])
    usage = {"prompt_tokens": 7, "total_tokens": 7}
    assert {k: body[k] for k in ("object", "model", "route", "provider", "dimensions", "usage")} == {
        "object": "list",
        "model": "m-1",
        "route": "emb",
        "provider": "upstream",
        "dimensions": 3,
        "usage": usage,
    }


def test_a_passage_gets_the_passage_prefix_and_a_route_without_normalisation_keeps_the_providers_vector() -> None:
    with gateway(answering(model=None), normalize=False) as (client, calls):
        request = {"model": "emb", "input": "a", "input_type": "passage"}
        response = client.post("/v1/embeddings", headers=AS_INGESTION, json=request)
    assert json.loads(calls[0].content)["input"] == ["p: a"]
    assert response.json()["data"] == [{"index": 0, "embedding": [1.0, 2.0, 2.0]}]
    assert response.json()["model"] == "m"  # a provider that names no model: the route's
    assert calls[0].headers["X-Correlation-Id"] == response.headers["X-Correlation-Id"]  # the one created here


def test_an_unknown_route_is_not_found_and_never_reaches_a_provider() -> None:  # acceptance criterion 1
    with gateway() as (client, calls):
        response = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"model": "other"})
    assert (error(response), calls) == ((404, "not_found", False), [])


@pytest.mark.parametrize(("given", "sent"), [("7", "7"), ("soon", "1")])
def test_a_provider_429_reaches_the_caller_as_429_with_retry_after(given: str, sent: str) -> None:  # criterion 2
    with gateway(lambda request: httpx.Response(429, headers={"Retry-After": given})) as (client, calls):
        response = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)
    assert (error(response), response.headers["Retry-After"], len(calls)) == ((429, "rate_limited", True), sent, 1)


def test_an_embedding_route_with_a_wrong_dimensions_value_keeps_the_gateway_not_ready() -> None:  # criterion 3
    with gateway(dimensions=4) as (client, _):  # the provider's vectors have 3
        assert client.get("/ready").status_code == 503
    with gateway() as (client, _):
        assert client.get("/ready").status_code == 200


def test_the_token_usage_of_each_request_is_in_its_response_and_in_the_metrics() -> None:  # acceptance criterion 5
    with gateway() as (client, _):
        for _ in range(2):
            assert (
                client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST).json()["usage"]["total_tokens"] == 7
            )
        client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"model": "other"})
        metrics = client.get("/metrics").text.splitlines()
    assert 'ig_gateway_tokens_total{route="emb",caller="ingestion"} 14' in metrics
    assert 'ig_gateway_requests_total{route="_unknown",caller="ingestion",outcome="not_found"} 1' in metrics
    assert 'ig_gateway_requests_total{route="emb",caller="ingestion",outcome="ok"} 2' in metrics
    assert 'ig_gateway_in_flight{route="emb"} 0' in metrics
    seconds = {line.rsplit(" ", 1)[0] for line in metrics if line.startswith("ig_gateway_request_seconds_total")}
    assert seconds == {  # latency by outcome too (08 §4)
        'ig_gateway_request_seconds_total{route="_unknown",caller="ingestion",outcome="not_found"}',
        'ig_gateway_request_seconds_total{route="emb",caller="ingestion",outcome="ok"}',
    }


def fails(status: int, **headers: str) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, headers=headers, json={"error": {"message": "no"}})


def raises(error: type[httpx.RequestError]) -> Callable[[httpx.Request], httpx.Response]:
    def respond(request: httpx.Request) -> httpx.Response:
        raise error("no", request=request)

    return respond


def not_finite(request: httpx.Request) -> httpx.Response:
    data = [{"index": i, "embedding": [math.nan, 1.0, 1.0]} for i in range(2)]
    return httpx.Response(200, content=json.dumps({"data": data}).encode())  # json.dumps writes NaN


def too_large(request: httpx.Request) -> httpx.Response:
    data = b",".join(b'{"index": %d, "embedding": [1%s, 1, 1]}' % (i, b"0" * 400) for i in range(2))
    return httpx.Response(200, content=b'{"data": [' + data + b"]}")  # an integer no float holds


def defect(request: httpx.Request) -> httpx.Response:
    """A failure that is no provider's: an error of the gateway itself after its probe."""
    if json.loads(request.content)["input"] == [api.PROBE]:
        return answer(request)
    raise RuntimeError("a defect")


@pytest.mark.parametrize(
    ("respond", "expected"),
    [
        (fails(500), (502, "upstream_error", True)),
        (raises(httpx.ConnectError), (503, "dependency_unavailable", True)),  # the backend is away (08 §6)
        (raises(httpx.ConnectTimeout), (503, "dependency_unavailable", True)),
        (raises(httpx.RemoteProtocolError), (502, "upstream_error", True)),  # it broke off: maybe the input
        (fails(401), (502, "upstream_error", False)),  # the provider refused the gateway's key
        (fails(403), (502, "upstream_error", False)),
        (fails(302), (502, "upstream_error", True)),  # a redirect is not followed
        (raises(httpx.DecodingError), (502, "upstream_error", True)),
        (fails(400), (400, "invalid_request", False)),
        (fails(408), (504, "upstream_timeout", True)),
        (raises(httpx.ReadTimeout), (504, "upstream_timeout", True)),
        (lambda request: httpx.Response(200, json={"data": []}), (502, "upstream_error", True)),  # no vectors
        (lambda request: httpx.Response(200, content=b"<html>"), (502, "upstream_error", True)),
        (answering(data=[{"index": i, "embedding": [0.0] * 3} for i in range(2)]), (502, "upstream_error", False)),
        (answering(usage=[7]), (502, "upstream_error", True)),
        (not_finite, (502, "upstream_error", True)),
        (too_large, (502, "upstream_error", True)),
        (defect, (500, "internal_error", True)),
    ],
)
def test_a_provider_failure_maps_to_its_error_after_exactly_one_attempt(
    respond: Callable[[httpx.Request], httpx.Response], expected: tuple[int, str, bool]
) -> None:  # 08 §6 error mapping; acceptance criterion 6
    with gateway(respond) as (client, calls):
        response = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)
        metrics = client.get("/metrics").text.splitlines()
    assert (error(response), len(calls)) == (expected, 1)
    assert 'ig_gateway_in_flight{route="emb"} 0' in metrics
    assert f'ig_gateway_requests_total{{route="emb",caller="ingestion",outcome="{expected[1]}"}} 1' in metrics
    if expected[1] == "invalid_request":
        assert response.json()["error"]["details"] == {"status": 400}


def waited(condition: Callable[[], bool], seconds: float = 10.0) -> bool:
    """Whether `condition` came true within `seconds`, asked every 10 ms."""
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


def test_a_route_that_failed_its_probe_is_probed_at_a_bounded_pace_until_it_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # 08 §7, rule 1: a gateway that started before its model server needs no restart
    monkeypatch.setattr(api, "PROBE_SECONDS", 0.05)
    respond = [raises(httpx.ConnectError)]
    with gateway(lambda request: respond[0](request)) as (client, calls):
        started = time.monotonic()
        assert waited(lambda: len(calls) >= 3)  # probed again, and again, while the backend is away
        assert client.get("/ready").status_code == 503
        assert len(calls) <= 2 * (time.monotonic() - started) / 0.05 + 2  # at its pace, not in a loop
        respond[0] = answer
        assert waited(lambda: client.get("/ready").status_code == 200)  # without a restart
        probes = len(calls)
        time.sleep(0.3)
        assert len(calls) == probes  # a route that passed is not probed again


def test_a_route_whose_backend_is_away_under_a_request_is_unready_until_its_probe_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # 08 §6, §7 rule 1
    monkeypatch.setattr(api, "PROBE_SECONDS", 0.05)
    respond = [answer]
    with gateway(lambda request: respond[0](request)) as (client, calls):
        time.sleep(0.2)
        assert (client.get("/ready").status_code, calls) == (200, [])  # a healthy route is not probed on a timer
        for away in (httpx.ConnectError, httpx.ConnectTimeout):
            respond[0] = raises(away)
            response = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)
            assert error(response) == (503, "dependency_unavailable", True)
            assert client.get("/ready").status_code == 503
            respond[0] = answer
            assert waited(lambda: client.get("/ready").status_code == 200)


@pytest.mark.parametrize(
    "respond", [fails(500), raises(httpx.ReadTimeout), raises(httpx.RemoteProtocolError), answering(data=[])]
)
def test_a_time_out_or_a_failure_the_backend_answers_leaves_the_route_ready(
    respond: Callable[[httpx.Request], httpx.Response], monkeypatch: pytest.MonkeyPatch
) -> None:  # 08 §7, rule 1: such a failure may be the input's, and its route stays as it is
    monkeypatch.setattr(api, "PROBE_SECONDS", 0.05)
    backend = [answer]
    with gateway(lambda request: backend[0](request)) as (client, calls):
        backend[0] = respond
        assert client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST).status_code in (502, 504)
        time.sleep(0.2)
        assert (client.get("/ready").status_code, len(calls)) == (200, 1)  # the request alone: no probe


def test_a_caller_needs_its_own_token_and_reaches_only_its_routes() -> None:  # 08 §10 security row
    request = {"json": REQUEST}
    with gateway() as (client, calls):
        assert error(client.post("/v1/embeddings", headers={"X-Caller": "ingestion"}, **request))[:2] == (
            401,
            "unauthenticated",
        )
        wrong = {"Authorization": "Bearer t-navigation", "X-Caller": "ingestion"}  # another service's token
        assert error(client.post("/v1/embeddings", headers=wrong, **request))[:2] == (401, "unauthenticated")
        navigation = {"Authorization": "Bearer t-navigation", "X-Caller": "navigation"}
        assert error(client.post("/v1/embeddings", headers=navigation, **request))[:2] == (403, "forbidden")
        assert (
            client.post("/v1/embeddings", headers={"Authorization": "Bearer t-ingestion"}, **request).status_code == 400
        )
        unconfigured = {"Authorization": "Bearer t-ingestion", "X-Caller": "description"}  # a caller with no token
        assert error(client.post("/v1/embeddings", headers=unconfigured, **request))[:2] == (401, "unauthenticated")
        latin = {"Authorization": b"Bearer t-ingesti\xe9n", "X-Caller": b"ingestion"}  # not ASCII
        assert error(client.post("/v1/embeddings", headers=latin, **request))[:2] == (401, "unauthenticated")
        assert error(client.get("/v1/routes", headers=wrong))[:2] == (401, "unauthenticated")
    assert calls == []


def test_a_token_that_is_not_ascii_matches_the_bytes_the_caller_sent() -> None:
    config_ = api.Config.model_validate(config())
    app = api.create(config_, ENVIRON | {"IG_TOKEN_INGESTION": "t-ingesti\u00f6n"}, 4096, httpx.MockTransport(answer))
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer t-ingesti\u00f6n".encode(), "X-Caller": b"ingestion"}  # UTF-8
        assert client.post("/v1/embeddings", headers=headers, json=REQUEST).status_code == 200


def test_a_batch_or_a_body_above_its_limit_is_refused_before_any_provider() -> None:
    with gateway(lambda request: httpx.Response(200, json={"data": []})) as (client, calls):
        batch = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"input": ["a"] * 5})
        body = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"input": ["a" * 5000]})
        full = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"input": ["a"] * 4})
    assert (error(batch), error(body)) == ((413, "payload_too_large", False),) * 2
    assert len(calls) == 1 and len(json.loads(calls[0].content)["input"]) == 4  # a full batch is one request
    assert error(full)[0] == 502  # this provider answers no vectors


@pytest.mark.parametrize(
    "change", [{"input": []}, {"input": [""]}, {"input_type": "other"}, {"model": "Emb"}, {"dimensions": 3}]
)
def test_a_malformed_request_is_invalid(change: dict[str, Any]) -> None:
    with gateway() as (client, calls):
        response = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | change)
    assert (error(response), calls) == ((400, "invalid_request", False), [])


def test_a_caller_that_disconnects_cancels_its_upstream_request() -> None:  # rule 5 of 08 §7
    async def scenario() -> tuple[bool, list[str]]:
        reached, cancelled = asyncio.Event(), asyncio.Event()

        async def provider(request: httpx.Request) -> httpx.Response:
            reached.set()
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return answer(request)

        app = api.create(api.Config.model_validate(config()), ENVIRON, 4096, httpx.MockTransport(provider))
        body = json.dumps(REQUEST).encode()
        incoming = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive() -> dict[str, Any]:
            if incoming:
                return incoming.pop()
            await reached.wait()  # the caller leaves while the provider works
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            pass

        headers = AS_INGESTION | {"Content-Type": "application/json", "Content-Length": str(len(body))}
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/v1/embeddings",
            "raw_path": b"/v1/embeddings",
            "query_string": b"",
            "root_path": "",
            "headers": [(name.lower().encode(), value.encode()) for name, value in headers.items()],
            "client": ("caller", 1),
            "server": ("gateway", 80),
        }
        await asyncio.wait_for(app(scope, receive, send), 10)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://gateway") as client:
            metrics = (await client.get("/metrics")).text.splitlines()
        return cancelled.is_set(), metrics

    cancelled, metrics = asyncio.run(scenario())
    assert cancelled
    assert 'ig_gateway_requests_total{route="emb",caller="ingestion",outcome="cancelled"} 1' in metrics
    assert 'ig_gateway_in_flight{route="emb"} 0' in metrics


def test_a_route_at_its_concurrency_limit_answers_429_without_reaching_a_provider() -> None:
    release = threading.Event()
    release.set()  # for the start-up probe

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.to_thread(release.wait, 10)  # bounded, so a request that should be refused cannot hang the test
        return answer(request)

    with gateway(slow, max_concurrency=1) as (client, calls), concurrent.futures.ThreadPoolExecutor(1) as pool:
        release.clear()
        first = pool.submit(client.post, "/v1/embeddings", headers=AS_INGESTION, json=REQUEST)
        while not calls and not first.done():  # the first request is with the provider
            time.sleep(0.01)
        second = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)
        release.set()
        assert first.result(timeout=30).status_code == 200
    assert (error(second), second.headers["Retry-After"], len(calls)) == ((429, "rate_limited", True), "1", 1)


def test_the_routes_a_caller_may_use_say_what_they_resolve_to() -> None:  # GW-4, for the profile check (08 §8)
    with gateway() as (client, _):
        mine = client.get("/v1/routes", headers=AS_INGESTION).json()
        others = client.get("/v1/routes", headers={"Authorization": "Bearer t-navigation", "X-Caller": "navigation"})
    assert mine == {
        "routes": [
            {
                "route": "emb",
                "capability": "embeddings",
                "provider": "upstream",
                "model": "m",
                "dimensions": 3,
                "normalize": True,
                "query_prefix": "q: ",
                "passage_prefix": "p: ",
                "max_batch": 4,
            }
        ]
    }
    assert others.json() == {"routes": []}


def test_no_text_and_no_vector_reaches_the_log(caplog: pytest.LogCaptureFixture) -> None:  # 08 §10 security row
    caplog.set_level(logging.DEBUG)
    with gateway() as (client, _):
        client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"input": ["confidential-text"]})
        client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST | {"input": ["x"] * 5})  # refused
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "embeddings" in logged and "confidential-text" not in logged and "0.333" not in logged


def test_a_backend_s_address_reaches_no_log(caplog: pytest.LogCaptureFixture) -> None:  # a server may check no caller
    caplog.set_level(logging.DEBUG)
    with gateway() as (client, calls):
        assert client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST).status_code == 200
    assert [call.url.host for call in calls] == ["upstream"]
    assert "http://upstream" not in " ".join(record.getMessage() for record in caplog.records)


@pytest.mark.parametrize(
    ("route", "refusal"),
    [
        ({"backend": "nope"}, "unknown backend nope"),
        ({"callers": ["ingestion", "description"]}, "callers without a token variable: description"),
        ({"timeouts": {"connect": 0, "read": 1, "write": 1, "pool": 1}}, "greater than 0"),
    ],
)
def test_a_routes_file_that_names_what_it_lacks_is_refused(route: dict[str, Any], refusal: str) -> None:
    with pytest.raises(pydantic.ValidationError, match=refusal):
        api.Config.model_validate(config(**route))


@pytest.mark.parametrize(
    ("environ", "refusal"),
    [
        ({k: v for k, v in ENVIRON.items() if k != "IG_KEY_UPSTREAM"}, "IG_KEY_UPSTREAM is not set"),
        (ENVIRON | {"IG_TOKEN_NAVIGATION": " "}, "IG_TOKEN_NAVIGATION is not set"),
        (ENVIRON | {"IG_TOKEN_NAVIGATION": "t-ingestion"}, "two callers have the same service token"),
    ],
)
def test_an_unset_variable_or_a_shared_token_is_refused_at_start(environ: dict[str, str], refusal: str) -> None:
    with pytest.raises(SystemExit, match=refusal) as refused:
        api.create(api.Config.model_validate(config()), environ, 4096)
    assert not {"k", "t-ingestion"} & set(str(refused.value).split())  # the variable, never a value


def test_the_stub_replays_one_model_s_recorded_vectors_and_seeds_every_other(tmp_path: Path) -> None:
    replay = tmp_path / "replay.json"
    replay.write_text(json.dumps({"model": "m", "vectors": {"q: a": [0.6, 0.8]}}), encoding="utf-8")
    with TestClient(stub.create(3, replay)) as client:

        def embedded(model: str, text: str) -> list[float]:
            answer = client.post("/v1/embeddings", json={"model": model, "input": [text]})
            return list(answer.json()["data"][0]["embedding"])

        assert embedded("m", "q: a") == [0.6, 0.8]
        assert embedded("m", "probe") == pytest.approx(stub.vector("probe", 2))  # the recorded vectors' dimension
        assert embedded("other", "q: a") == pytest.approx(stub.vector("q: a", 3))


def test_the_stub_model_server_gives_deterministic_unit_vectors_through_the_gateway() -> None:
    model_server = httpx.ASGITransport(app=stub.create(3))
    app = api.create(api.Config.model_validate(config()), ENVIRON, 4096, model_server)
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200  # the probe passed
        first, again = (client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST).json() for _ in range(2))
    assert first["data"] == again["data"]
    vectors = [item["embedding"] for item in first["data"]]
    assert vectors[0] != vectors[1] and all(math.isclose(math.hypot(*v), 1) for v in vectors)
    assert stub.vector("q: a", 3) == pytest.approx(vectors[0])  # the route's prefix reached the model


def predictions(request: httpx.Request) -> httpx.Response:
    """Vertex AI's answer to `:predict`: `answer`'s vectors in input order, two tokens per input."""
    count = len(json.loads(request.content)["instances"])
    stats = {"token_count": 2, "truncated": False}
    vectors = [[1.0 if j == i else 2.0 for j in range(3)] for i in range(count)]
    return httpx.Response(
        200, json={"predictions": [{"embeddings": {"values": v, "statistics": stats}} for v in vectors]}
    )


@pytest.fixture
def on_vertex(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], dict[str, str]]:
    """`config()` with its backend on Vertex AI, and an environment naming an authorized user's credentials file whose
    token fetch gives `token-<n>` at its n-th call."""
    routes = config()
    routes["backends"]["upstream"] = {"type": "vertex", "base_url": "https://vertex/models", "key_variable": "IG_KEY"}
    path = tmp_path / "credentials.json"
    path.write_text(
        json.dumps({"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"})
    )
    fetched = itertools.count(1)

    def refresh(credentials: google.oauth2.credentials.Credentials, request: object) -> None:
        credentials.token = f"token-{next(fetched)}"  # for an hour, as the token server gives it
        credentials.expiry = datetime.datetime.now(datetime.UTC).replace(tzinfo=None) + datetime.timedelta(hours=1)

    monkeypatch.setattr(google.oauth2.credentials.Credentials, "refresh", refresh)
    return routes, ENVIRON | {"IG_KEY": str(path)}


def test_a_vertex_route_sends_the_task_type_and_dimensions_under_one_fetched_token(
    on_vertex: tuple[dict[str, Any], dict[str, str]],
) -> None:
    routes, environ = on_vertex
    calls: list[httpx.Request] = []
    app = api.create(
        api.Config.model_validate(routes),
        environ,
        4096,
        httpx.MockTransport(lambda r: calls.append(r) or predictions(r)),
    )
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200  # the probe passed
        body = client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST).json()
    probe, request = calls
    assert str(request.url) == "https://vertex/models/m:predict"
    assert [call.headers["Authorization"] for call in calls] == ["Bearer token-1"] * 2  # fetched once, then kept
    assert json.loads(request.content) == {
        "instances": [
            {"content": "q: a", "task_type": "RETRIEVAL_QUERY"},
            {"content": "q: b", "task_type": "RETRIEVAL_QUERY"},
        ],
        "parameters": {"outputDimensionality": 3, "autoTruncate": False},  # a text above the limit is refused, not cut
    }
    assert json.loads(probe.content)["instances"][0]["task_type"] == "RETRIEVAL_DOCUMENT"  # a probe is a passage
    assert body["data"][0]["embedding"] == pytest.approx([1 / 3, 2 / 3, 2 / 3])  # the provider's is not of unit length
    assert (body["model"], body["usage"]) == ("m", {"prompt_tokens": 4, "total_tokens": 4})


def test_vertex_credentials_refused_by_the_token_server_fail_every_request_and_a_bad_file_refuses_the_start(
    on_vertex: tuple[dict[str, Any], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    routes, environ = on_vertex

    def refused(credentials: object, request: object) -> None:
        raise google.auth.exceptions.RefreshError("invalid_grant")

    monkeypatch.setattr(google.oauth2.credentials.Credentials, "refresh", refused)
    calls: list[httpx.Request] = []
    app = api.create(
        api.Config.model_validate(routes),
        environ,
        4096,
        httpx.MockTransport(lambda r: calls.append(r) or predictions(r)),
    )
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 503
        assert (error(client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)), calls) == (
            (502, "upstream_error", False),
            [],
        )
    with pytest.raises(SystemExit, match="Vertex AI credentials file"):
        api.create(api.Config.model_validate(routes), environ | {"IG_KEY": environ["IG_KEY"] + ".gone"}, 4096)
    Path(environ["IG_KEY"]).write_text(json.dumps({"type": "external_account"}), encoding="utf-8")
    with pytest.raises(SystemExit, match="neither authorized_user nor service_account"):  # it could run a program
        api.create(api.Config.model_validate(routes), environ, 4096)


def test_a_vertex_token_server_out_of_reach_leaves_the_gateway_unready_and_every_request_retryable(
    on_vertex: tuple[dict[str, Any], dict[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    routes, environ = on_vertex

    def away(credentials: object, request: object) -> None:
        raise google.auth.exceptions.TransportError("connection refused")

    monkeypatch.setattr(google.oauth2.credentials.Credentials, "refresh", away)
    calls: list[httpx.Request] = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or predictions(r))
    app = api.create(api.Config.model_validate(routes), environ, 4096, transport)
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 503  # the probe found the token server away
        assert (error(client.post("/v1/embeddings", headers=AS_INGESTION, json=REQUEST)), calls) == (
            (503, "dependency_unavailable", True),  # 08 §3.1: the caller waits and asks again
            [],
        )
