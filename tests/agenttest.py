"""A model by script and a navigation by rule, for the tests of the agent's loop and of its turns."""

import copy
import datetime as dt
import functools
import json
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import yaml
from ig_agent import loop, navigation
from ig_agent.profile import NOTE, QUESTION, Profile
from ig_agent.transcript import (
    Answer,
    Basis,
    Earlier,
    Generated,
    MarkStep,
    StepRef,
    StoredNote,
    ToolStep,
    Usage,
)
from ig_agent.workspace import FOLDERS, Changed
from ig_agent.workspace import MOST as NOTES
from ig_common.worker import JobFailed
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
READS = [calls(("read", {"refs": ["chunk:1"], "around": n})) for n in (1, 2)]  # two, since no call is run twice
CUT, EMPTY, BROKEN = says("The first wo", "length"), says(""), says("The first wo", "broken")
BREAKS = {  # what the gateway's client raises once a part of a reply was shown
    "broken": JobFailed("upstream_error", "the gateway's stream ended before its last chunk", retryable=True),
    "declined": JobFailed("content_rejected", "the model declined", retryable=False),
}
NO_TEXT = JobFailed("content_rejected", "backend b answered no text", retryable=False)


def pieces(message: dict[str, Any]) -> list[dict[str, str]]:
    """A message's texts as the gateway streams them."""
    empty = dict.fromkeys(("reasoning", "content"), "")
    of = {name: message.get(name) or "" for name in empty}
    return [empty | {name: text[i : i + 7]} for name, text in of.items() for i in range(0, len(text), 7)]


class Model:
    """The gateway's chat: it answers by `script`, the last reply again and again, and keeps what it was sent. Its usage
    counts a token for every `rate` characters. What it says is given to `piece` first; one of `BREAKS` ends there, and
    a request without tools is refused a reply that holds no text."""

    def __init__(self, *script: Reply | Callable[[dict[str, Any]], Reply], rate: float = 2.2) -> None:
        self.script, self.rate, self.sent, self.until = script, rate, list[dict[str, Any]](), list[float]()
        self.lock = threading.Lock()

    def __call__(
        self, body: dict[str, Any], until: float = 0.0, piece: Callable[[dict[str, Any]], None] = lambda delta: None
    ) -> dict[str, Any]:
        with self.lock:
            valid("llm-gateway", "ChatRequest", body)
            self.sent.append(copy.deepcopy(body))
            self.until.append(until)
            reply = self.script[min(len(self.sent), len(self.script)) - 1]
        reply = reply(body) if callable(reply) else reply
        message = {key: value for key, value in reply["message"].items() if value is not None}
        for delta in pieces(message):
            piece(delta)
        if failure := BREAKS.get(reply["finish_reason"]):
            raise failure
        if reply["finish_reason"] == "stop" and not message["content"] and "tools" not in body:
            raise NO_TEXT
        choice = {"index": 0, "message": {"role": "assistant"} | message, "finish_reason": reply["finish_reason"]}
        sent = json.dumps([body["messages"], body.get("tools")], ensure_ascii=False)
        prompt, given = round(len(sent) / self.rate), 50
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


SCOPE = {"all": [{"mentions": ["entity:5"], "link": "any"}]}


def extract(text: str, chunk: int = 1) -> dict[str, Any]:
    """Navigation's answer to a reading of one chunk, whole."""
    one = {"document": DOCUMENT, "chunks": [f"chunk:{chunk}"], "starts": [0], "text": text}
    one |= {"complete": True, "next": None}
    body = {"extracts": [one], "chars": len(text), "truncated": False, "left": {"documents": 0, "chunks": 0}}
    valid("navigation", "ReadResponse", body | {"basis": BASIS})
    return body | {"basis": BASIS}


def part(*chunks: int, left: int) -> dict[str, Any]:
    """Navigation's answer to a reading of a scope that holds these chunks and `left` more."""
    whole = extract("The text.")
    whole["extracts"] = [extract("The text.", chunk)["extracts"][0] for chunk in chunks]
    return whole | {"truncated": left > 0, "left": {"documents": left, "chunks": left}}


def node(number: int, **more: Any) -> dict[str, Any]:
    """A domain of the map, described and with entities of two types."""
    counts = {"organization": {"entities": 40 - number, "density": 0.51234, "top": ["Name One", "Name Two"]}}
    counts |= {"place": {"entities": 5, "density": 0.1, "top": []}}
    about = {"node_ref": f"community:{number}", "level": 2, "x": 0.1, "y": 0.2, "r": 0.3, "size": 1000 - number}
    about |= {"title": f"Topic {number}", "lead": f"What topic {number} is about.", "top_terms": ["one", "two", "six"]}
    about |= {"summary_state": "fresh", "entity_counts": counts, "entity_counts_partial": False}
    return about | {"documents": ["Notes A", "Notes B"]} | more


def top(*nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None, **basis: Any) -> dict[str, Any]:
    """Navigation's answers that a turn's card is made of, by the last segments of their paths."""
    dated = {"documents": 12, "from": "2023-01", "to": "2024-06-30"}
    facts = {
        "documents": 14,
        "chunks": 210,
        "dated": dated,
        "kinds": [{"kind": "note", "documents": 9}],
        "other_kinds": 0,
    }
    answer = {"nodes": [*nodes], "edges": edges or [], "truncated": False, "basis": BASIS | basis}
    types = {"extractor_profile": "e@1", "labels": ["organization", "place"]}
    for name, one in (("Map", answer), ("DocumentFacts", facts), ("EntityTypes", types)):
        valid("navigation", name, one)
    return {"map": answer, "documents": facts, "entity-types": types}


def graph(answer: Callable[[str, dict[str, Any]], dict[str, Any]], card: dict[str, Any] | None = None) -> httpx.Client:
    """Navigation's client over `answer`, which has a request's last path segment and its body, and over the answers
    that the card is made of."""
    of_card = card or top(node(1), node(2))

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.rpartition("/")[2]
        if request.method == "GET" and path in of_card:
            given = of_card[path]
            return given if isinstance(given, httpx.Response) else httpx.Response(200, json=given)
        body = json.loads(request.content or "{}")
        if path == "search:batch":  # each of its questions as the search for it alone, which `answer` knows
            return httpx.Response(
                200, json={"answers": [answer("search", body | {"query": one}) for one in body.pop("queries")]}
            )
        return httpx.Response(200, json=answer(path, body))

    return httpx.Client(base_url="http://n", transport=httpx.MockTransport(handle))


def lying(communities: int = 0) -> dict[str, Any]:
    """A facet by community over the passages of a turn: they lie in so many, each of a long title, or in none."""
    items = [
        {"ref": f"community:{n}", "level": 1, "size": 90, "title": "A long title " * 20, "top_terms": ["one"]}
        | {"chunks": 9, "share": 0.5, "of_item": 0.1}
        for n in range(1, communities + 1)
    ]
    said = {"items": items, "total": communities, "truncated": False, "next_cursor": None, "basis": BASIS}
    return said | {"scope_size": {"documents": 1, "chunks": 9}, "resolved": []}


def small(path: str, body: dict[str, Any]) -> dict[str, Any]:
    return found() if path == "search" else extract("The text.")


SHIPPED = {
    one["name"]: one["config"]
    for one in json.loads((Path(loop.__file__).parent / "profiles.json").read_text(encoding="utf-8"))
}
WINDOWS = {"window-200k": 200_000, "window-64k": 64_000, "window-32k": 32_000}
MOST = 16_384


class Stopped(Exception):
    pass


class Kept:
    """A store in memory (`loop.Store`), which may stop the turn at a write. An earlier turn was given `chunk:1`, so
    that a turn may begin with a reading."""

    def __init__(self, stop: int | None = None, earlier: list[Earlier] | None = None) -> None:
        self.steps, self.usage, self.basis = list[loop.Step](), Usage(), None
        self.answer: Answer | None = None
        self.held, self.before = dict[str, StoredNote](), earlier or []
        self.writes, self.stop = 0, stop

    @property
    def rows(self) -> list[loop.Step]:
        """The rows after the first, which is the card's."""
        [card, *rows] = self.steps
        assert isinstance(card, ToolStep) and (card.tool, card.call, card.input) == ("map", 0, {})
        return rows

    def look(self) -> None:
        if self.writes == self.stop:
            raise Stopped

    def put(self, steps: list[loop.Step], usage: Usage, basis: Basis | None, notes: Changed) -> None:
        self.look()
        self.writes += 1
        self.steps, self.usage, self.basis = self.steps + steps, usage, basis
        self.held = {path: note for path, note in (self.held | notes).items() if note}

    def refs(self) -> list[StepRef]:
        steps = [step for step in self.steps if isinstance(step, ToolStep)]
        before = StepRef(ref="chunk:1", read=False, title=None, document=None)
        return [before, *(ref for step in steps for ref in step.refs)]

    def notes(self) -> list[StoredNote]:
        return [*self.held.values()]

    def log(self, most: int) -> list[ToolStep]:
        return [step for step in reversed(self.steps) if isinstance(step, ToolStep)][:most]

    def earlier(self) -> list[Earlier]:
        return self.before

    def answered(self, answer: Answer, notes: Changed) -> None:
        self.answer = answer
        self.held |= {path: note for path, note in notes.items() if note}


def profile(name: str = "window-200k", **changed: dict[str, Any]) -> Profile:
    """A shipped profile with what is `changed` of its parts; the passages that a turn opens with are asked for, and so
    is a look at what a draft leaves out."""
    config = SHIPPED[name]
    changed["context"] = {"nearest_chars": 0, "look_on": False} | changed.get("context", {})
    return Profile.model_validate(config | {part: config[part] | more for part, more in changed.items()})


def turned(
    model: Model,
    given: Profile | None = None,
    answer: Callable[[str, dict[str, Any]], dict[str, Any]] = small,
    kept: Kept | None = None,
    question: str = "What is said of A?",
    window: int = 200_000,
    most: int = MOST,
    card: dict[str, Any] | None = None,
) -> tuple[list[Any], Kept]:
    """A turn to its end: what its stream gave, and what was kept."""
    store = kept or Kept()
    client = navigation.Navigation(graph(answer, card))
    turn = loop.Turn(question, "c", READER, "agent@1", given or profile(), window, most, model, client, store)
    return [*loop.run(turn)], store


def marks(kept: Kept) -> list[tuple[int, str, dict[str, Any]]]:
    return [(step.call, step.code, step.details) for step in kept.steps if isinstance(step, MarkStep)]


def asked(model: Model) -> list[tuple[str, int]]:
    return [(body.get("tool_choice"), body["max_tokens"]) for body in model.sent]


def note(path: str, body: str, **more: Any) -> StoredNote:
    """A note of a session, as one that an earlier turn wrote."""
    now = dt.datetime.now(dt.UTC)
    fields = {"title": "T", "description": "D", "status": "draft", "updated_at": now}
    fields |= {"type": FOLDERS.get(path.partition("/")[0], "plan"), "generated": Generated(by="agent:a@1", at=now)}
    return StoredNote(path=path, body=body, **fields | more)


def full(notes: int = NOTES) -> Kept:
    """The store of a turn whose session is at every one of its bounds, or has fewer `notes`."""
    long = {"title": "t" * 200, "description": "d" * 200}
    paths = ["plan.md", *(f"findings/n-{n}.md" for n in range(notes - 1))]
    kept = Kept(earlier=[Earlier("q" * QUESTION, "answered", Answer(text="a" * 30_000))] * 100)
    kept.held = {path: note(path, "b" * NOTE, **long) for path in paths}
    return kept
