"""The LLM gateway's client (08 §6): each caller sends its own name and token, asks for passage or query vectors, and
streams a chat completion."""

import functools
import json
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from ig_common import gateway
from ig_common.worker import JobFailed

PROFILE = gateway.Embedding(
    route="r", expected_model="m", dimensions=2, normalise=True, centring="none", storage="full"
)


def test_a_caller_names_itself_and_asks_for_query_vectors() -> None:
    heard: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        heard.append(request)
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.6, 0.8]}]})

    client = gateway.client("http://gateway", "secret", "navigation", httpx.MockTransport(answer))
    call = functools.partial(gateway.request, client)
    assert gateway.vectors(call, PROFILE, ["a question"], input_type="query") == [[0.6, 0.8]]
    assert gateway.vectors(call, PROFILE, ["a passage"]) == [[0.6, 0.8]]
    assert [(r.headers["X-Caller"], r.headers["Authorization"]) for r in heard] == 2 * [("navigation", "Bearer secret")]
    assert [json.loads(r.content)["input_type"] for r in heard] == ["query", "passage"]


def test_a_text_that_is_refused_costs_no_other_its_vector() -> None:
    asked: list[list[str]] = []

    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        texts = (body or {})["input"]
        asked.append(texts)
        if "odd" in texts:
            raise JobFailed("upstream_error", "403", retryable=False)
        return {"data": [{"index": at, "embedding": [float(text), 0.0]} for at, text in enumerate(texts)]}

    found = gateway.vectors_or_none(call, PROFILE, ["1", "2", "odd", "4", "5"])
    assert found == [[1.0, 0.0], [2.0, 0.0], None, [4.0, 0.0], [5.0, 0.0]]
    assert asked == [["1", "2", "odd", "4", "5"], ["1", "2"], ["odd", "4", "5"], ["odd"], ["4", "5"]]


def refusing(code: str, retryable: bool) -> gateway.Call:
    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        raise JobFailed(code, "", retryable=retryable)

    return call


@pytest.mark.parametrize(
    ("code", "retryable"),
    [("upstream_error", True), ("dependency_unavailable", False), ("upstream_error", False)],  # the last: a wrong key
)
def test_a_failure_that_is_not_the_text_s_is_raised(code: str, retryable: bool) -> None:
    with pytest.raises(JobFailed) as raised:
        gateway.vectors_or_none(refusing(code, retryable), PROFILE, ["1", "2"])
    assert (raised.value.code, raised.value.retryable) == (code, retryable)


def test_texts_may_be_refused_with_none_beside_them_that_is_not() -> None:
    asked = []

    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        asked.append((body or {})["input"])
        if any("odd" in text for text in asked[-1]):
            raise JobFailed("upstream_error", "403", retryable=False)
        return {"data": [{"index": 0, "embedding": [1.0, 0.0]}]}

    assert gateway.vectors_or_none(call, PROFILE, ["odd", "odder"]) == [None, None]
    assert asked == [["odd", "odder"], ["odd"], ["odder"], ["a"]]
    assert gateway.vectors_or_none(call, PROFILE, ["odd"]) == [None]


def test_a_wrong_key_is_met_at_a_text_asked_for_alone_too() -> None:
    with pytest.raises(JobFailed):
        gateway.vectors_or_none(refusing("upstream_error", False), PROFILE, ["1"])


def test_a_caller_bounds_how_long_a_request_may_take() -> None:
    assert gateway.client("http://gateway", "t", "ingestion").timeout == httpx.Timeout(90, connect=5)
    assert gateway.client("http://gateway", "t", "navigation", timeout=0.5).timeout == httpx.Timeout(0.5)


def chunk(content: str | None = None, finish: str | None = None, usage: dict[str, int] | None = None) -> str:
    delta = {} if content is None else {"content": content}
    body = {"id": "x", "object": "chat.completion.chunk", "created": 0, "model": "m", "route": "summary"}
    body |= {"provider": "stub", "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    return f"data: {json.dumps(body | ({'usage': usage} if usage else {}))}\n\n"


USAGE = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
BODY: dict[str, Any] = {"model": "summary", "messages": []}
FAILED = 'event: error\ndata: {"error": {"code": "rate_limited", "message": "cut", "retryable": true}}\n\n'


def streamed(client: httpx.Client, piece: Callable[[str], None], deadline: float) -> tuple[str, str, dict[str, int]]:
    """The text of `BODY`'s answer, its pieces passed on, its finish reason and its usage, by `deadline`."""
    said = gateway.turn(client, BODY, lambda delta: piece(delta["content"]), deadline, bounded=True)
    [choice] = said["choices"]
    return choice["message"]["content"], choice["finish_reason"], said["usage"]


@pytest.mark.parametrize(
    ("answer", "found"),
    [
        (
            httpx.Response(200, text=chunk("Hel") + chunk("lo.") + chunk(None, "stop", USAGE) + "data: [DONE]\n\n"),
            ("Hello.", "stop", USAGE),
        ),
        (httpx.Response(200, text=chunk(None, "length", USAGE) + "data: [DONE]\n\n"), ("", "length", USAGE)),
        (httpx.Response(200, text=chunk("Hel") + FAILED), ("rate_limited", True)),  # the event's own error
        (httpx.Response(200, text=chunk("Hel") + chunk("lo.")), ("upstream_error", True)),  # no last chunk
        (httpx.Response(200, text=chunk("Hel") + chunk(None, "stop")), ("upstream_error", True)),  # one without usage
        (
            httpx.Response(422, json={"error": {"code": "content_rejected", "message": "no", "retryable": False}}),
            ("content_rejected", False),
        ),
        (httpx.Response(502, text="not JSON"), ("upstream_error", True)),
        (httpx.Response(200, text="data: {not json\n\n"), ("upstream_error", True)),  # a chunk that is none
    ],
)
def test_a_streamed_completion_passes_its_text_as_it_comes_and_raises_a_failure_before_or_after_it(
    answer: httpx.Response, found: tuple[Any, ...]
) -> None:
    heard: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        heard.append(json.loads(request.content))
        return answer

    pieces: list[str] = []
    client = gateway.client("http://gateway", "secret", "description", httpx.MockTransport(respond))
    try:
        assert streamed(client, pieces.append, time.monotonic() + 0.4) == found  # before a pause
        assert "".join(pieces) == found[0]
    except JobFailed as failure:
        assert (failure.code, failure.retryable) == found
    assert [body["stream"] for body in heard] == [True]  # one attempt


def test_a_streamed_completion_that_cannot_reach_the_gateway_is_dependency_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = gateway.client("http://gateway", "secret", "description", httpx.MockTransport(refuse))
    with pytest.raises(JobFailed) as raised:
        streamed(client, print, time.monotonic() + 0.4)
    assert (raised.value.code, raised.value.retryable) == ("dependency_unavailable", True)


def test_a_retryable_failure_before_any_text_is_sent_again_and_one_after_it_is_not() -> None:
    busy = httpx.Response(429, json={"error": {"code": "rate_limited", "message": "busy", "retryable": True}})
    good = httpx.Response(200, text=chunk("Hel") + chunk("lo.") + chunk(None, "stop", USAGE) + "data: [DONE]\n\n")
    answers = [busy, good]
    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(lambda _: answers.pop(0)))
    assert streamed(client, [].append, time.monotonic() + 5) == ("Hello.", "stop", USAGE)
    late = httpx.Response(200, text=chunk("Hel") + FAILED)
    answers[:] = [late, busy]
    with pytest.raises(JobFailed) as raised:
        streamed(client, [].append, time.monotonic() + 5)
    assert (raised.value.code, answers) == ("rate_limited", [busy])  # text had come: one attempt


def test_a_request_is_sent_again_after_pauses_that_double_and_is_announced_each_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    busy = httpx.Response(429, json={"error": {"code": "rate_limited", "message": "busy", "retryable": True}})
    answers, pauses, begun = [busy, busy, busy, httpx.Response(200, json={"ok": True})], list[float](), list[int]()
    monkeypatch.setattr(gateway.time, "sleep", pauses.append)
    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: answers.pop(0)))
    said = gateway.request(
        client, "POST", "/x", {}, deadline=time.monotonic() + 60, before=lambda: begun.append(len(answers))
    )
    assert (said, pauses, begun) == ({"ok": True}, [0.5, 1.0, 2.0], [4, 3, 2, 1])


def test_a_streamed_turn_gives_what_it_shows_and_then_its_closing_chunk_and_is_not_asked_again_once_it_showed() -> None:
    message = {"role": "assistant", "content": "Hello.", "replay": {"role": "assistant"}}
    last = json.loads(chunk(None, "stop", USAGE).removeprefix("data: "))
    last["choices"][0] |= {"message": message, "delta": {"role": "assistant"}}  # as a server that streams no turn sends
    thought = chunk().replace('"delta": {}', '"delta": {"role": "assistant", "reasoning": "So."}')
    busy = httpx.Response(429, json={"error": {"code": "rate_limited", "message": "busy", "retryable": True}})
    good = httpx.Response(200, text=thought + chunk("Hello.") + f"data: {json.dumps(last)}\n\ndata: [DONE]\n\n")
    answers, shown, begun = [busy, good], list[dict[str, Any]](), list[int]()
    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: answers.pop(0)))
    until = time.monotonic() + 5
    assert gateway.turn(client, BODY, shown.append, until, before=lambda: begun.append(len(answers))) == last
    assert shown == [{"role": "assistant", "reasoning": "So."}, {"content": "Hello."}] and begun == [2, 1]
    del last["choices"][0]["message"]  # as of a request without tools
    answers[:] = [httpx.Response(200, text=thought + chunk("Hel") + chunk("lo.") + f"data: {json.dumps(last)}\n\n")]
    said = gateway.turn(client, BODY, shown.append, until)["choices"][0]
    assert (said["message"], said["finish_reason"]) == ({"role": "assistant", "content": "Hello."}, "stop")
    answers[:] = [httpx.Response(200, text=thought + FAILED), busy]
    with pytest.raises(JobFailed) as raised:
        gateway.turn(client, BODY, shown.append, time.monotonic() + 5)
    assert (raised.value.code, answers) == ("rate_limited", [busy])


@pytest.mark.parametrize("fault", [InterruptedError, KeyError, httpx.ReadTimeout("of another call")])
def test_what_is_raised_where_a_piece_is_taken_or_an_attempt_begins_ends_the_call_as_itself(fault: Any) -> None:
    def raises(*_: Any) -> None:
        raise fault

    good = httpx.Response(200, text=chunk("Hello."))
    answers = [good, good]
    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: answers.pop()))
    until, kind = time.monotonic() + 5, fault if isinstance(fault, type) else type(fault)
    with pytest.raises(kind):
        gateway.turn(client, BODY, raises, until)
    assert len(answers) == 1
    for call in (
        lambda: gateway.turn(client, BODY, print, until, before=raises),
        lambda: gateway.request(client, "GET", "/x", deadline=until, before=raises),
    ):
        with pytest.raises(kind):
            call()
    assert len(answers) == 1  # neither was sent


def test_a_failure_to_begin_an_attempt_is_not_tried_again() -> None:
    begun: list[int] = []

    def refused() -> None:
        begun.append(1)
        raise JobFailed("rate_limited", "of the caller's own", retryable=True)

    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: httpx.Response(200)))
    with pytest.raises(JobFailed):
        gateway.turn(client, BODY, print, time.monotonic() + 1, before=refused)
    assert begun == [1]


def test_nothing_after_its_closing_chunk_takes_a_whole_turn_away() -> None:
    def broken() -> Iterator[bytes]:
        yield (chunk("Hello.") + chunk(None, "stop", USAGE)).encode()
        raise httpx.ReadError("the connection broke")

    answer = httpx.Response(200, content=broken())
    client = gateway.client("http://gateway", "t", "agent", httpx.MockTransport(lambda _: answer))
    assert gateway.turn(client, BODY, [].append, time.monotonic() + 5)["usage"] == USAGE


def test_a_bounded_call_and_a_stream_end_by_their_deadline() -> None:
    timeouts: list[float] = []

    def respond(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"ok": True})

    def slow() -> Iterator[bytes]:
        yield chunk("Hel").encode()
        time.sleep(0.3)
        yield (chunk("lo.") + chunk(None, "stop", USAGE)).encode()

    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(respond))
    assert gateway.request(client, "POST", "/x", {}, deadline=time.monotonic() + 2, bounded=True) == {"ok": True}
    assert gateway.request(client, "POST", "/x", {}, deadline=time.monotonic() + 2) == {"ok": True}
    assert 0 < timeouts[0] <= 2 and timeouts[1] == 90  # what is left, else the client's own
    passed = time.monotonic() - 1
    for call in (
        lambda: gateway.request(client, "POST", "/x", {}, deadline=passed, bounded=True),
        lambda: streamed(client, [].append, passed),
        lambda: streamed(
            gateway.client(
                "http://gateway", "t", "d", httpx.MockTransport(lambda _: httpx.Response(200, content=slow()))
            ),
            [].append,
            time.monotonic() + 0.2,
        ),
    ):
        with pytest.raises(JobFailed) as raised:
            call()
        assert (raised.value.code, raised.value.retryable) == ("upstream_timeout", True)
    assert len(timeouts) == 2  # neither call past its deadline was sent
    late = gateway.client(
        "http://gateway", "t", "a", httpx.MockTransport(lambda _: httpx.Response(200, content=slow()))
    )
    assert gateway.turn(late, BODY, [].append, time.monotonic() + 0.2)["usage"] == USAGE  # not bounded: waited for
    with pytest.raises(JobFailed):
        gateway.turn(client, BODY, [].append, passed)  # and sent once at the least, with the client's own timeout
    assert timeouts[2:] == [90]


def test_a_silent_gateway_is_upstream_timeout_and_one_that_cannot_be_reached_dependency_unavailable() -> None:
    def silent(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("no answer", request=request)

    def away(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    client = gateway.client("http://gateway", "t", "description", httpx.MockTransport(silent))
    found = []
    for call in (
        lambda: gateway.request(client, "POST", "/x", {}, deadline=time.monotonic() + 0.1, bounded=True),
        lambda: streamed(client, [].append, time.monotonic() + 0.1),
        lambda: gateway.request(client, "POST", "/x", {}),  # the client's own timeout: connected, and silent
        lambda: gateway.request(gateway.client("http://gateway", "t", "d", httpx.MockTransport(away)), "GET", "/x"),
    ):
        with pytest.raises(JobFailed) as raised:
            call()
        found.append(raised.value.code)
    assert found == ["upstream_timeout", "upstream_timeout", "upstream_timeout", "dependency_unavailable"]
