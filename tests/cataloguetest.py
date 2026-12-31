"""What the tests of the agent's tools without a corpus share: a navigation by script, and a call of a tool on it."""

import json
import uuid
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import httpx
import yaml
from ig_agent import catalogue, navigation
from jsonschema import Draft202012Validator
from referencing import Registry
from referencing.jsonschema import DRAFT202012

CONTRACTS = Path(__file__).resolve().parents[1] / "docs" / "ssd" / "contracts"
READER = navigation.Reader("reader-1", "reader", str(uuid.uuid4()))
BASIS = {"epoch": 3, "run_id": "00000000-0000-4000-8000-0000000000aa"}
DOCUMENT = {"ref": f"document:{uuid.UUID(int=7)}", "title": "Notes «A»", "date": "2024-01-15", "kind": None}
SCOPE = {"all": [{"in": ["community:7"]}, {"any": [{"text": ["AB-14"]}, {"mentions": ["entity:5"], "link": "any"}]}]}


@cache
def registry(contract: str) -> Registry:
    """The contract file `contract`, read once."""
    loaded = yaml.safe_load((CONTRACTS / f"{contract}.openapi.yaml").read_text(encoding="utf-8"))
    return Registry().with_resource("urn:c", DRAFT202012.create_resource(loaded))


def valid(contract: str, schema: str, document: Any) -> None:
    """Raises unless `document` is a `schema` of the contract file `contract`."""
    of = {"$ref": f"urn:c#/components/schemas/{schema}"}
    Draft202012Validator(of, registry=registry(contract)).validate(document)


Answer = Callable[[dict[str, Any]], httpx.Response]


def each(answer: Answer, request: httpx.Request) -> httpx.Response:
    """Navigation's answer to a `request`: to one for several questions, what `answer` gives for a search for each."""
    body = json.loads(request.content)
    if not request.url.path.endswith("/search:batch"):
        return answer(body)
    found = [answer(body | {"query": thing}) for thing in body.pop("queries")]
    for one in found:  # what is no answer of a search is navigation's answer to the request
        if not one.is_success or not one.content.startswith(b"{"):
            return one
    return httpx.Response(200, json={"answers": [one.json() for one in found]})


def asked(
    answer: Answer, name: str, arguments: dict[str, Any], bound: int = 12000, cards: bool = False
) -> tuple[Any, list[httpx.Request]]:
    """A call of the tool on a navigation that answers with `answer`, and the requests it got; with `cards`, as a
    profile whose `context.cards` is on calls it."""
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return each(answer, request)

    graph = navigation.Navigation(httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle)))
    return catalogue.run(graph, name, arguments, "c", READER, bound, cards=cards), sent


def sought(sent: list[httpx.Request], key: str = "queries") -> list[Any]:
    """Of the requests of a search, which are sent at once, what each holds under `key`, by their first questions."""
    bodies = sorted((json.loads(request.content) for request in sent), key=lambda body: body["queries"])
    return [body[key] for body in bodies]


def found(result: Any) -> dict[str, Any]:
    """What a result holds, less what it says at its end of what to do next."""
    return json.loads(result.content)


def hit(number: int, **more: Any) -> dict[str, Any]:
    found = {"chunk_id": number, "score": 1 / number, "rank": number, "role": "base", "document": DOCUMENT}
    return found | {"snippet": f"Snippet {number}. " * 10, "topics": []} | more


def lain(*topics: tuple[int, int | None]) -> list[dict[str, Any]]:
    """The topics that navigation says a passage lies in, each with its community or none."""
    return [{"ref": f"concept:{key}", "community": above and f"community:{above}"} for key, above in topics]


def hits(count: int, **more: Any) -> Answer:
    body = {"results": [hit(n) for n in range(1, count + 1)], "mode_used": "bridge", "basis": BASIS} | more
    valid("navigation", "SearchResponse", body)
    return lambda _: httpx.Response(200, json=body)


def refusal(status: int, code: str, retryable: bool, **more: Any) -> httpx.Response:
    error = {"code": code, "message": f"it is {code}", "retryable": retryable, "correlation_id": READER.correlation_id}
    return httpx.Response(status, json={"error": error | more})


def texts(body: dict[str, Any], documents: int, chunk: int, topics: Any = ()) -> httpx.Response:
    """Navigation's reading of `documents` documents of one chunk each: those that its budget holds whole, or the first
    one cut, whose `next` is the chunk after it and which `left` does not count (07 §7.8); each lies in `topics`."""
    budget = body["max_chars"]
    given = min(documents, budget // chunk) or 1
    text = ('A "b"\n' * chunk)[: min(chunk, budget)]
    whole = len(text) == chunk
    extracts = [
        {"document": DOCUMENT, "chunks": [f"chunk:{n}"], "starts": [0], "text": text, "complete": whole, "next": None}
        | {"topics": [*topics]}
        for n in range(1, given + 1)
    ]
    left = {"documents": documents - given, "chunks": documents - given}
    truncated = not whole or left["chunks"] > 0
    answer = {"extracts": extracts, "chars": given * len(text), "truncated": truncated, "left": left}
    valid("navigation", "ReadResponse", answer | {"basis": BASIS})
    return httpx.Response(200, json=answer | {"basis": BASIS})
