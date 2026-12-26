"""A deterministic model server for `dev` and `ci` (11 §3): `python -m ig_llm_gateway.stub`.

It answers the OpenAI-compatible `POST /v1/embeddings` for any model with, for each text, a unit vector seeded by the
text, of the parity route's 384 dimensions. It is no model: equal texts get equal vectors, and nothing else holds.
With `IG_STUB_REPLAY`, a file of one model's recorded vectors by text (`tools/retrieval/harness.py replay`), it answers
that model's requests with them; a text the file lacks, as the gateway's start-up probe, gets a seeded vector of their
dimension.

It also answers the Anthropic Messages API's `POST /v1/messages`, the chat routes' provider in `dev` and `ci` (08 §9): a
sentence that counts the words it read, a token being a word, cut by `max_tokens`; with `stream: true` the same answer
as the provider's events, a text delta per word. A model name switches it: `summary` answers in the shape of a summary
(06 §7.5: a body, a `Title:` line and an empty `Links:` line; valid under the prompt's versions 2 and 3), the base
routes file's summary route; and for the gateway's tests (08 §10), `think` leads with a thinking block of `THINKING`
tokens, `refuse` declines, `late-refusal` declines after its text, `empty` answers no text, `slow` answers after two
seconds, `shapeless` answers JSON without a message's fields, `plain` answers text that is no JSON, and
`error:<status>:<type>[:<error code>[:<message>]]` answers that provider error. A stream only: `break` breaks the
connection after the first word, `fail` sends an error event after it and `fail-first` before it, `pause` waits after it
until the reader leaves, which sets `app.state.left`, and `recorded` replays `RECORDED`, the provider's own stream of
one request, recorded by WP8.2's smoke with its message id replaced. `app.state.asked` holds the bodies of its latest
Messages requests.

The model `agent` runs a script of tool calls over a request's tools, told by the request alone (docs/agent/04 §9): one
call of the first tool, once its result is there two calls in one turn, the first tool's and the last one's, then text,
which cites the first chunk that the results name; text at once where the request's choice is `none`. A call's arguments
are its schema's least value (`filled`), and a sentence stands beside it. A turn leads with a thinking block where the
request thinks, its text empty unless the request has it shown, as the provider's is.

`POST /v1/chat/completions` is the OpenAI chat API's, for the `openai` backend type: the same answers, whole, streamed
or in error, in that API's shape (`completion`), each message with a field of the server's own, `reasoning`.
"""

import asyncio
import hashlib
import json
import math
import random
import re
import threading
from collections import deque
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from ig_common import http, logs, settings

THINKING = 5  # the tokens of the `think` model's thinking block, which count toward `max_tokens`
OVERLOADED = {"type": "error", "error": {"type": "overloaded_error", "message": "the stub's error"}}
RECORDED = Path(__file__).with_name("recorded.sse")
STOPS = {"end_turn": "stop", "max_tokens": "length", "tool_use": "tool_calls", "refusal": "content_filter"}

SUMMARY = (
    "The passages hold {words} words between them. This text stands in for their summary, since the stub is no model;"
    " every node gets the same kind of text.\n\nWhat the passages have in common is not read here, and neither is what"
    " each of them adds: a model would say it in this paragraph and would name the passage it took each statement from,"
    " as this sentence does with the first one [1].\n\nWhat the rest of the subject holds is not said either. A summary"
    " that a reader can rely on needs a chat model behind the route.\n\nTitle: A summary of {words} words\nLinks:"
)


def vector(text: str, dimensions: int) -> list[float]:
    rng = random.Random(hashlib.sha256(text.encode()).digest())
    values = [rng.gauss(0.0, 1.0) for _ in range(dimensions)]
    norm = math.hypot(*values)
    return [value / norm for value in values]


def filled(schema: dict[str, Any]) -> Any:
    """The least value of the schema's form: an object's required properties, the first of several forms.
    ponytail: no `$ref` and no pattern; added when a tool's schema has one."""
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return filled(options[0])
    if "const" in schema or "enum" in schema:
        return schema["const"] if "const" in schema else schema["enum"][0]
    if schema["type"] == "object":
        return {name: filled(schema["properties"][name]) for name in schema.get("required", [])}
    if schema["type"] == "array":
        return [filled(schema["items"])] * schema.get("minItems", 0)
    return {"string": "stub", "integer": 1, "number": 1.5, "boolean": True, "null": None}[schema["type"]]


def scripted(tools: list[dict[str, Any]], rounds: int, seed: str) -> list[dict[str, Any]]:
    """The `tool_use` blocks of the model `agent` after `rounds` answered turns."""
    called = [tools[0]] if rounds == 0 else [tools[0], tools[-1]] if rounds == 1 else []
    return [
        {"type": "tool_use", "id": f"toolu_{seed}_{i}", "name": tool["name"], "input": filled(tool["input_schema"])}
        for i, tool in enumerate(called)
    ]


def message(body: dict[str, Any]) -> dict[str, Any] | Response:
    """The Messages API's answer to `body`, as the module docstring describes it."""
    model, cap = body["model"], body["max_tokens"]
    if model == "shapeless":
        return JSONResponse({"type": "message"})
    if model == "plain":
        return PlainTextResponse("An answer.")
    if model.startswith("error:"):
        _, status, kind, *more = str(model).split(":", 4)
        code, said, *_ = more + ["", ""]
        details = {"details": {"error_code": code}} if code else {}
        error = {"type": kind, "message": said or "the stub's error"} | details
        headers = {"request-id": "req_stub"} | ({"Retry-After": "7"} if status == "429" else {})
        return JSONResponse({"type": "error", "error": error}, status_code=int(status), headers=headers)
    parts = [body.get("system") or ""] + [m["content"] for m in body["messages"]]
    blocks = [block for part in parts if isinstance(part, list) for block in part]
    texts = [part for part in parts if isinstance(part, str)]
    read = " ".join(texts + [block.get("text") or block.get("content") or "" for block in blocks]).split()
    seed = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]
    calls = []
    if model == "agent" and body.get("tools") and body["tool_choice"]["type"] == "auto":
        turns = [m["content"] for m in body["messages"] if m["role"] == "user" and isinstance(m["content"], list)]
        calls = scripted(body["tools"], len(turns), seed)
    content: list[dict[str, Any]] = []
    thinks = model == "think" or model == "agent" and body["thinking"]["type"] == "adaptive"
    thought = min(THINKING, cap) if thinks else 0
    if thought:
        shown = "A thought." if body["thinking"].get("display") == "summarized" else ""
        content.append({"type": "thinking", "thinking": shown, "signature": "stub"})
    text = SUMMARY.format(words=len(read)) if model == "summary" else f"An answer to {len(read)} words."
    if calls:
        text = "A look at what is there."
    elif model == "agent" and (named := re.search(r"chunk:\d+", " ".join(b.get("content") or "" for b in blocks))):
        text += f" It rests on one passage [{named[0]}]."
    reply = [] if model in ("refuse", "empty") else text.split(" ")  # a line break stays inside its word
    kept = reply[: cap - thought]
    if kept:
        content.append({"type": "text", "text": " ".join(kept)})
    cut = len(kept) < len(reply) or thought == cap
    stop = "refusal" if model in ("refuse", "late-refusal") else "max_tokens" if cut else "end_turn"
    if calls:
        content, stop = content + calls, "tool_use"
    return {
        "id": f"msg_{seed}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": len(read),
            "output_tokens": thought + len(kept),
            "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
        },
    }


def events(answer: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """`answer` as the provider streams it: `(event name, data)` in order."""
    begun: dict[str, Any] = answer | {
        "content": [],
        "stop_reason": None,
        "usage": answer["usage"] | {"output_tokens": 1},
    }
    out: list[tuple[str, dict[str, Any]]] = [("message_start", {"type": "message_start", "message": begun})]
    for index, block in enumerate(answer["content"]):
        if block["type"] == "thinking":
            empty = block | {"thinking": "", "signature": ""}
            deltas = [
                {"type": "thinking_delta", "thinking": block["thinking"]},
                {"type": "signature_delta", "signature": block["signature"]},
            ]
        elif block["type"] == "tool_use":
            empty, given = block | {"input": {}}, json.dumps(block["input"])
            deltas = [{"type": "input_json_delta", "partial_json": part} for part in (given[:5], given[5:])]
        else:
            empty = block | {"text": ""}
            words = block["text"].split(" ")
            deltas = [{"type": "text_delta", "text": (" " if i else "") + word} for i, word in enumerate(words)]
        out.append(("content_block_start", {"type": "content_block_start", "index": index, "content_block": empty}))
        out.extend(
            ("content_block_delta", {"type": "content_block_delta", "index": index, "delta": delta}) for delta in deltas
        )
        out.append(("content_block_stop", {"type": "content_block_stop", "index": index}))
    stopped = {"stop_reason": answer["stop_reason"], "stop_sequence": None}
    usage = {"output_tokens": answer["usage"]["output_tokens"]}
    out.append(("message_delta", {"type": "message_delta", "delta": stopped, "usage": usage}))
    return out + [("message_stop", {"type": "message_stop"})]


def completion(body: dict[str, Any]) -> dict[str, Any] | Response:
    """The OpenAI chat API's answer to `body`: what `message` answers to the same request, in that API's shape."""
    turns: list[dict[str, Any]] = []
    for sent in body["messages"]:
        if sent["role"] != "tool":
            turns.append({"role": sent["role"], "content": sent.get("content") or ""})
        elif isinstance(turns[-1]["content"], list):
            turns[-1]["content"].append({"content": sent["content"]})
        else:
            turns.append({"role": "user", "content": [{"content": sent["content"]}]})
    asked = {"model": body["model"], "max_tokens": body["max_tokens"], "messages": turns}
    if tools := body.get("tools"):
        functions = [tool["function"] for tool in tools]
        schemas = [{"name": function["name"], "input_schema": function["parameters"]} for function in functions]
        asked |= {"tools": schemas, "tool_choice": {"type": body["tool_choice"]}}
    answer = message(asked | {"thinking": {"type": "disabled"}})
    if isinstance(answer, Response):
        return answer
    said: dict[str, Any] = {"role": "assistant", "content": None, "reasoning": "A thought."}
    for block in answer["content"]:
        if block["type"] == "text":
            said["content"] = block["text"]
        elif block["type"] == "tool_use":
            function = {"name": block["name"], "arguments": json.dumps(block["input"])}
            said.setdefault("tool_calls", []).append({"id": block["id"], "type": "function", "function": function})
    prompt, output = answer["usage"]["input_tokens"], answer["usage"]["output_tokens"]
    return {
        "id": answer["id"],
        "object": "chat.completion",
        "created": 0,
        "model": answer["model"],
        "choices": [{"index": 0, "message": said, "finish_reason": STOPS[answer["stop_reason"]]}],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": output,
            "total_tokens": prompt + output,
            "prompt_tokens_details": {"cached_tokens": 0},
        },
    }


def chunks(answer: dict[str, Any], usage: bool) -> list[dict[str, Any]]:
    """`answer` as an OpenAI-compatible server streams it, with a last chunk of the `usage` where it was asked for."""
    [choice] = answer["choices"]
    words = (choice["message"]["content"] or "").split(" ")
    deltas = [{"role": "assistant", "content": ""}]
    deltas += [{"content": (" " if i else "") + word} for i, word in enumerate(words) if word]
    shared = {"id": answer["id"], "object": "chat.completion.chunk", "created": 0, "model": answer["model"]}
    out = [shared | {"choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas]
    out.append(shared | {"choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}]})
    return out + ([shared | {"choices": [], "usage": answer["usage"]}] if usage else [])


async def played(stream: str) -> AsyncIterator[str]:
    """The events of a recorded event stream, one at a time."""
    for block in filter(None, stream.split("\n\n")):
        yield block + "\n\n"


def create(dimensions: int, replay: Path | None = None) -> FastAPI:
    app = FastAPI(title="Model stub")
    app.state.asked = deque(maxlen=100)  # a stub in a stack runs for long
    app.state.left = threading.Event()
    replayed, recorded = None, {}
    if replay:
        loaded = json.loads(replay.read_text(encoding="utf-8"))
        replayed, recorded = loaded["model"], loaded["vectors"]

    def embedding(text: str, model: str) -> list[float]:
        if model != replayed:
            return vector(text, dimensions)
        return recorded.get(text) or vector(text, len(next(iter(recorded.values()))))

    @app.post("/v1/embeddings")
    def embeddings(body: dict[str, Any]) -> dict[str, Any]:
        texts = [body["input"]] if isinstance(body["input"], str) else body["input"]
        data = [
            {"object": "embedding", "index": i, "embedding": embedding(text, body["model"])}
            for i, text in enumerate(texts)
        ]
        words = sum(len(text.split()) for text in texts)
        return {
            "object": "list",
            "model": body["model"],
            "data": data,
            "usage": {"prompt_tokens": words, "total_tokens": words},
        }

    @app.post("/v1/messages", response_model=None)
    async def messages(request: Request) -> dict[str, Any] | Response:
        body = await request.json()
        app.state.asked.append(body)
        model = body["model"]
        if model == "slow":
            await asyncio.sleep(2)
        answer = message(body)
        if not body.get("stream") or isinstance(answer, Response):
            return answer
        if model == "recorded":
            return http.events(played(RECORDED.read_text(encoding="utf-8")))
        sent = events(answer)
        texts = [i for i, (_, data) in enumerate(sent) if data.get("delta", {}).get("type") == "text_delta"]
        return streamed(model, [http.event(json.dumps(data), name) for name, data in sent], texts, "error")

    @app.post("/v1/chat/completions", response_model=None)
    async def completions(request: Request) -> dict[str, Any] | Response:
        body = await request.json()
        app.state.asked.append(body)
        if body["model"] == "slow":
            await asyncio.sleep(2)
        answer = completion(body)
        if not body.get("stream") or isinstance(answer, Response):
            return answer
        parts = chunks(answer, body.get("stream_options", {}).get("include_usage", False))
        texts = [i for i, part in enumerate(parts) if part["choices"] and part["choices"][0]["delta"].get("content")]
        sent = [http.event(json.dumps(part)) for part in parts] + [http.event("[DONE]")]
        return streamed(body["model"], sent, texts, None)

    def streamed(model: str, sent: list[str], texts: list[int], error: str | None) -> Response:
        """The events `sent`, whose texts are at `texts`, as the stream of `model`: one that fails does so with an event
        named `error`."""
        if model in ("break", "fail", "pause"):
            sent = sent[: texts[0] + 1] + ([http.event(json.dumps(OVERLOADED), error)] if model == "fail" else [])
        elif model == "fail-first":
            sent = sent[:1] + [http.event(json.dumps(OVERLOADED), error)]

        async def playing() -> AsyncIterator[str]:
            for event in sent:
                yield event
            if model == "break":
                raise ConnectionError("the stub breaks the stream")  # the server drops the connection
            if model == "pause":
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    app.state.left.set()
                    raise

        return http.events(playing())

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


class Settings(settings.Settings):
    stub_http_host: str = "127.0.0.1"  # a container sets 0.0.0.0
    stub_replay: Path | None = None


def main() -> None:
    config = settings.load(Settings)
    logs.configure("embedding-stub")
    uvicorn.run(
        create(384, config.stub_replay), host=config.stub_http_host, port=8000, log_config=None
    )  # the parity route's dimension


if __name__ == "__main__":
    main()
