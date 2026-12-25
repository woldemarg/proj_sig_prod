"""A model by script and a navigation by rule, for the tests of the agent's loop and of its turns."""

import copy
import functools
import json
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import yaml
from ig_agent import navigation
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

CONTRACTS = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts"
READER = navigation.Reader("reader-1", "reader", str(uuid.uuid4()))
BASIS = {"epoch": 3, "run_id": "00000000-0000-4000-8000-0000000000aa"}
DOCUMENT = {"ref": f"document:{uuid.UUID(int=7)}", "title": "Notes «A»", "date": "2024-01-15", "kind": None}
Reply = dict[str, Any]


@functools.cache
def schema(contract: str, name: str) -> Draft202012Validator:
    loaded = yaml.safe_load((CONTRACTS / f"{contract}.openapi.yaml").read_text(encoding="utf-8"))
    registry: Registry = Registry().with_resource("urn:c", DRAFT202012.create_resource(loaded))
    return Draft202012Validator({"$ref": f"urn:c#/components/schemas/{name}"}, registry=registry)


def valid(contract: str, name: str, document: Any) -> None:
    """Raises unless `document` is a `name` of the contract file `contract`."""
    schema(contract, name).validate(document)


def calls(*asked: tuple[str, Any], say: str = "", think: str | None = None) -> Reply:
    """A reply that calls tools: each its name and its arguments, a text as it stands."""
    named = [
        {"id": f"t{n}", "type": "function", "function": {"name": name, "arguments": given}}
        for n, (name, given) in enumerate(
            (name, given if isinstance(given, str) else json.dumps(given)) for name, given in asked
        )
    ]
    message = {"content": say, "tool_calls": named, "replay": {"blocks": len(named)}, "reasoning": think}
    return {"finish_reason": "tool_calls", "message": message}


def says(text: str, finish: str = "stop", think: str | None = None) -> Reply:
    return {"finish_reason": finish, "message": {"content": text, "reasoning": think}}


LOOK = calls(("search", {"query": "q"}))
CUT, EMPTY = says("The first wo", "length"), says("")


class Model:
    """The gateway's chat: it answers by `script`, the last reply again and again, and keeps what it was sent. Its usage
    counts a token for every `rate` characters."""

    def __init__(self, *script: Reply | Callable[[dict[str, Any]], Reply], rate: float = 2.2) -> None:
        self.script, self.rate, self.sent, self.until = script, rate, list[dict[str, Any]](), list[float]()
        self.lock = threading.Lock()

    def __call__(self, body: dict[str, Any], until: float = 0.0) -> dict[str, Any]:
        with self.lock:
            valid("llm-gateway", "ChatRequest", body)
            self.sent.append(copy.deepcopy(body))
            self.until.append(until)
            reply = self.script[min(len(self.sent), len(self.script)) - 1]
        reply = reply(body) if callable(reply) else reply
        message = {key: value for key, value in reply["message"].items() if value is not None}
        choice = {"index": 0, "message": {"role": "assistant"} | message, "finish_reason": reply["finish_reason"]}
        prompt, given = round(len(json.dumps([body["messages"], body["tools"]], ensure_ascii=False)) / self.rate), 50
        usage = {"prompt_tokens": prompt, "completion_tokens": given, "total_tokens": prompt + given}
        head = {"id": "x", "object": "chat.completion", "created": 1, "model": "m-1", "route": "agent", "provider": "p"}
        answer = head | {"choices": [choice], "usage": usage | {"cached_prompt_tokens": 7}}
        valid("llm-gateway", "ChatResponse", answer)
        return answer


def hit(number: int, **more: Any) -> dict[str, Any]:
    found = {"chunk_id": number, "score": 1 / number, "rank": number, "role": "base", "document": DOCUMENT}
    return found | {"snippet": f"Snippet {number}. " * 10} | more


def found(count: int = 2, **more: Any) -> dict[str, Any]:
    body = {"results": [hit(n) for n in range(1, count + 1)], "mode_used": "bridge", "basis": BASIS} | more
    valid("navigation", "SearchResponse", body)
    return body


def extract(text: str, chunk: int = 1) -> dict[str, Any]:
    """Navigation's answer to a reading of one chunk, whole."""
    one = {"document": DOCUMENT, "chunks": [f"chunk:{chunk}"], "complete": True, "next": None, "text": text}
    body = {"extracts": [one], "chars": len(text), "truncated": False, "left": {"documents": 0, "chunks": 0}}
    valid("navigation", "ReadResponse", body | {"basis": BASIS})
    return body | {"basis": BASIS}


def graph(answer: Callable[[str, dict[str, Any]], dict[str, Any]]) -> httpx.Client:
    """Navigation's client over `answer`, which has a request's last path segment and its body."""

    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=answer(request.url.path.rpartition("/")[2], json.loads(request.content)))

    return httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle))


def small(path: str, body: dict[str, Any]) -> dict[str, Any]:
    return found() if path == "search" else extract("The text.")
