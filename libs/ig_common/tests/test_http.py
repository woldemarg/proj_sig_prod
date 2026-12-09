"""The HTTP base (10 §7, §9; 09 §10) on a toy app: errors, identity, correlation, health, readiness and metrics."""

import asyncio
import contextlib
import importlib.metadata
import json
import threading
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Annotated, Literal

import httpx
import pytest
import uvicorn
from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from ig_common import http, settings
from pydantic import BaseModel

ADMIN = {"X-User-Id": "u1", "X-User-Roles": "admin"}


class Thing(BaseModel):
    size: int
    counts: dict[Literal["small"], int] = {}


def toy(ready: bool = True) -> FastAPI:
    app = http.create_app("toy", "0", ready=lambda: ready, metrics=lambda: "toy_up 1\n")

    @app.get("/v1/things/{thing_id}")
    def get(thing_id: int, who: Annotated[str, Depends(http.role("operator"))]) -> dict[str, object]:
        if thing_id == 0:
            raise http.ApiError("not_found", "no thing 0", {"thing_id": 0})
        if thing_id == 1:
            raise RuntimeError("secret detail")
        return {"thing_id": thing_id, "user": who}

    @app.post("/v1/things")
    def post(thing: Thing, who: Annotated[str, Depends(http.role("admin"))]) -> Thing:
        return thing

    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(toy())


def test_a_request_without_a_user_is_unauthenticated_and_one_without_the_role_forbidden(client: TestClient) -> None:
    for headers, status, code in (
        ({}, 401, "unauthenticated"),
        ({"X-User-Id": " ", "X-User-Roles": "admin"}, 401, "unauthenticated"),
        ({"X-User-Id": "u1"}, 403, "forbidden"),
        ({"X-User-Id": "u1", "X-User-Roles": "reader, curator"}, 403, "forbidden"),
    ):
        response = client.get("/v1/things/2", headers=headers)
        assert (response.status_code, response.json()["error"]["code"]) == (status, code)
        assert response.json()["error"]["retryable"] is False
    response = client.post("/v1/things", json={"size": "x"})  # identity comes before the body
    assert response.status_code == 401


def test_a_role_includes_the_roles_below_it(client: TestClient) -> None:
    response = client.get("/v1/things/2", headers={"X-User-Id": "u1", "X-User-Roles": "reader, admin"})
    assert response.json() == {"thing_id": 2, "user": "u1"}
    operator = {"X-User-Id": "u1", "X-User-Roles": "operator"}
    assert client.get("/v1/things/2", headers=operator).status_code == 200
    assert client.post("/v1/things", json={"size": 1}, headers=operator).status_code == 403


def test_errors_carry_the_code_s_status_and_the_request_s_correlation_id(client: TestClient) -> None:
    correlation = str(uuid.uuid4())
    response = client.get("/v1/things/0", headers=ADMIN | {"X-Correlation-Id": correlation})
    assert response.status_code == 404
    assert response.headers["X-Correlation-Id"] == correlation
    assert response.json() == {
        "error": {
            "code": "not_found",
            "message": "no thing 0",
            "retryable": False,
            "details": {"thing_id": 0},
            "correlation_id": correlation,
        }
    }


def test_a_missing_or_malformed_correlation_id_is_replaced_by_a_new_one(client: TestClient) -> None:
    for headers in (ADMIN, ADMIN | {"X-Correlation-Id": "not-a-uuid"}):
        response = client.get("/v1/things/2", headers=headers)
        assert uuid.UUID(response.headers["X-Correlation-Id"])


def test_a_malformed_request_is_invalid_and_names_the_field_without_echoing_the_input(client: TestClient) -> None:
    response = client.post("/v1/things", json={"size": "secret input"}, headers=ADMIN)
    assert (response.status_code, response.json()["error"]["code"]) == (400, "invalid_request")
    assert response.json()["error"]["details"] == {"fields": ["body.size"]}
    assert "secret input" not in response.text
    assert client.get("/v1/things/x", headers=ADMIN).json()["error"]["details"] == {"fields": ["path.thing_id"]}
    response = client.post("/v1/things", json={"size": 1, "counts": {"secret key": "x"}}, headers=ADMIN)
    assert response.json()["error"]["details"] == {"fields": ["body.counts"]}  # a bad key and its bad value
    assert "secret key" not in response.text


def test_an_unknown_path_is_not_found_and_a_wrong_method_invalid(client: TestClient) -> None:
    response = client.get("/v1/nothing", headers=ADMIN)
    assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    response = client.delete("/v1/things/2", headers=ADMIN)
    assert (response.status_code, response.json()["error"]["code"]) == (400, "invalid_request")


def test_an_unexpected_error_is_an_internal_error_without_its_detail(caplog: pytest.LogCaptureFixture) -> None:
    response = TestClient(toy()).get("/v1/things/1", headers=ADMIN)
    error = response.json()["error"]
    assert (response.status_code, error["code"], error["retryable"]) == (500, "internal_error", True)
    assert "secret detail" not in response.text
    assert error["correlation_id"] == response.headers["X-Correlation-Id"]
    assert "secret detail" in caplog.text  # the log keeps it


def test_health_ready_and_metrics_need_no_identity() -> None:
    client = TestClient(toy())
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    metrics = client.get("/metrics")
    assert (metrics.text, metrics.headers["content-type"].split(";")[0]) == ("toy_up 1\n", "text/plain")
    not_ready = TestClient(toy(ready=False)).get("/ready")
    assert (not_ready.status_code, not_ready.json()["error"]["code"]) == (503, "dependency_unavailable")
    assert not_ready.json()["error"]["retryable"] is True


def test_a_body_above_the_limit_or_without_a_length_is_too_large_before_it_is_read() -> None:
    app = http.create_app("toy", "0", ready=lambda: True, metrics=lambda: "", max_body_bytes=12)

    @app.post("/v1/things")
    def post(thing: Thing) -> Thing:
        return thing

    client = TestClient(app)
    json_body = {"Content-Type": "application/json"}
    assert client.post("/v1/things", content=b'{"size": 1} ', headers=json_body).json() == {"size": 1, "counts": {}}
    for content in (b'{"size": 1}  ', iter([b'{"size": 1}'])):  # one byte above the limit; no length
        response = client.post("/v1/things", content=content, headers=json_body)
        assert (response.status_code, response.json()["error"]["code"]) == (413, "payload_too_large")


def test_an_error_may_override_the_retryable_of_its_code_and_carry_headers() -> None:
    app = http.create_app("toy", "0", ready=lambda: True, metrics=lambda: "")

    @app.get("/v1/slow")
    def slow() -> None:
        raise http.ApiError("rate_limited", "wait", retryable=False, headers={"Retry-After": "5"})

    response = TestClient(app).get("/v1/slow")
    assert (response.status_code, response.json()["error"]["retryable"], response.headers["Retry-After"]) == (
        429,
        False,
        "5",
    )


def test_a_readiness_check_that_raises_is_not_ready() -> None:
    def broken() -> bool:
        raise OSError("refused")

    app = http.create_app("toy", "0", ready=broken, metrics=lambda: "")
    assert TestClient(app).get("/ready").status_code == 503


def test_diagnostics_give_an_operator_the_build_and_the_settings_but_every_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Toy(settings.Settings):
        database_url: settings.Secret
        service_token: settings.Secret
        toy_url: str
        toy_port: settings.Port = 1

    monkeypatch.setattr(settings, "EFFECTIVE", {})
    env = {"IG_DATABASE_URL": "postgresql://u:pw-1@db/x", "IG_SERVICE_TOKEN": "tok-2", "IG_TOY_URL": "http://gw"}
    loaded = settings.load(Toy, env)
    client = TestClient(toy())
    assert client.get("/diagnostics").status_code == 401
    assert client.get("/diagnostics", headers={"X-User-Id": "u1", "X-User-Roles": "curator"}).status_code == 403
    answer = client.get("/diagnostics", headers={"X-User-Id": "u1", "X-User-Roles": "operator"})
    assert answer.json()["settings"] == {"toy_url": "http://gw", "toy_port": 1}
    assert answer.json()["build"]["ig-common"] == importlib.metadata.version("ig-common")
    assert "pw-1" not in answer.text + repr(loaded) and "tok-2" not in answer.text + repr(loaded)


@contextlib.contextmanager
def serving(app: FastAPI) -> Iterator[str]:
    """`app` on a free loopback port, for what the test client cannot show: it reads a whole body before it answers."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)


def test_an_event_stream_passes_the_middleware_as_it_comes_and_a_caller_that_leaves_cancels_it() -> None:
    release, left = threading.Event(), threading.Event()
    app = http.create_app("toy", "0", ready=lambda: True, metrics=lambda: "")

    @app.get("/v1/events")
    async def stream() -> StreamingResponse:
        async def events() -> AsyncIterator[str]:
            yield http.event(json.dumps({"n": 1}))
            try:
                await asyncio.to_thread(release.wait, 10)  # until the caller has read the first event
                yield http.event(json.dumps({"code": "x"}), "error")
                await asyncio.sleep(30)  # the caller leaves meanwhile
            except asyncio.CancelledError:
                left.set()
                raise

        return http.events(events())

    with serving(app) as url, httpx.Client(base_url=url, timeout=5) as client:
        with client.stream("GET", "/v1/events") as response:
            lines = response.iter_lines()
            first = next(lines)  # a buffering middleware would hold it until the stream ends
            release.set()
            rest = [next(lines) for _ in range(4)]
        assert left.wait(5)
    assert (first, rest) == ('data: {"n": 1}', ["", "event: error", 'data: {"code": "x"}', ""])
    assert response.headers["Content-Type"].startswith("text/event-stream")
    assert response.headers["Cache-Control"] == "no-cache"
    assert uuid.UUID(response.headers["X-Correlation-Id"])
