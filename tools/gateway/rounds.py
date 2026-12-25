"""The A4 gate (docs/plans/scope-and-tool-calling.md, A4.4): exchanges of tool calls through the gateway's own app with
the chat provider behind a route, over a made-up corpus (`made_up.py`), and its rules
(docs/reports/scope-and-tool-calling.md); and, as the block E6, the probe of what a turn's reasoning shows
(docs/reports/agent-service.md).

    python tools/gateway/rounds.py <routes file> <route> <folder> [E1 E2 E3 E4 E5 E6 | judge]

The routes file is one the gateway takes, with the caller `agent` and the route on an `anthropic` backend; keys and
tokens come from the variables it names. The folder, outside the repository, gets each request as the provider was sent
it with the answer as it came (`wire/<n>.json`), and a line for each request in `rounds.jsonl`. Every request is paid
for: they are counted over all runs into the folder, and the 241st is refused before it is sent. The blocks asked for
run in their order, the first five by default, and E6 alone; what the folder holds is then judged and printed, exit code
1 when a rule that was read does not hold. `judge` in their place sends nothing.

An assistant turn goes back exactly as the gateway returned it. Whether the provider was sent back what it had answered
is read from the wire: the answer's blocks are put together from its events here, without the SDK the adapter uses.
"""

import json
import os
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import made_up
from fastapi.testclient import TestClient
from ig_llm_gateway import api, chat
from jsonschema import Draft202012Validator

CAP = 240  # requests, over every run into one folder
LEAST = 6144  # tokens of the first request: half as many again as the largest smallest cacheable prefix, 4,096
ROUNDS = 16  # the most requests of one exchange
MOST = 4096  # tokens of an answer, thinking among them
LOOPS = ("E1", "E2", "E4", "E6")  # the blocks of whole exchanges
CACHED = ("E1", "E2", "E6")  # those whose every request but the first of an exchange begins with the one before it
CALLED, PROBE = 10, 25  # E6: the turns of calls it reads, and the most requests it sends for them
INTENT = "\n\nBefore a set of tool calls say in one sentence what you will look for."
RETRIES, PAUSE = 2, 20.0  # of a failure the gateway calls retryable, and the seconds before each


def blocks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The content blocks that a streamed answer's events spell."""
    out: dict[int, dict[str, Any]] = {}
    inputs: defaultdict[int, str] = defaultdict(str)
    for event in events:
        if event["type"] == "content_block_start":
            out[event["index"]] = dict(event["content_block"])
        elif event["type"] == "content_block_delta":
            block, delta = out[event["index"]], event["delta"]
            if delta["type"] == "input_json_delta":
                inputs[event["index"]] += delta["partial_json"]
            else:  # a text, a thinking or a signature
                [name] = delta.keys() - {"type"}
                block[name] = (block.get(name) or "") + delta[name]
    for index, text in inputs.items():
        if text:
            out[index]["input"] = json.loads(text)
    return [out[index] for index in sorted(out)]


def concludes(text: str, title: str) -> bool:
    """Whether an answer ends its reading in `title`: the last one it names before it says "the largest"."""
    return re.findall(r"Paper \d+", text.partition(" the larg")[0])[-1:] == [title]


class Wire(httpx2.AsyncBaseTransport):
    """The provider's transport with its record: what was sent, and the answer as it came. No header is kept, since one
    holds the key."""

    def __init__(self, folder: Path) -> None:
        self.inner, self.folder = httpx2.AsyncHTTPTransport(), folder

    def sent(self) -> int:
        return len(list(self.folder.glob("*.json")))

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        path = self.folder / f"{self.sent() + 1}.json"
        held: dict[str, Any] = {"request": json.loads(await request.aread())}
        path.write_text(json.dumps(held), encoding="utf-8")  # counted before it is sent
        request.headers["accept-encoding"] = "identity"
        response = await self.inner.handle_async_request(request)
        held["status"], parts = response.status_code, []

        class Kept(httpx2.AsyncByteStream):
            async def __aiter__(self) -> AsyncIterator[bytes]:
                async for part in response.stream:  # type: ignore[union-attr]
                    parts.append(part)
                    yield part

            async def aclose(self) -> None:
                await response.stream.aclose()  # type: ignore[union-attr]
                body = b"".join(parts).decode()
                lines = [line[5:] for line in body.splitlines() if line.startswith("data:")]
                held["events" if lines else "body"] = [json.loads(line) for line in lines] if lines else body
                path.write_text(json.dumps(held, ensure_ascii=False), encoding="utf-8")

        return httpx2.Response(response.status_code, headers=response.headers, stream=Kept(), request=request)


class Run:
    """The exchanges of one folder, through a gateway's `client` on `route`."""

    def __init__(self, client: TestClient, route: str, token: str, folder: Path) -> None:
        self.client, self.route, self.folder = client, route, folder
        self.headers = {"Authorization": f"Bearer {token}", "X-Caller": "agent"}
        self.log = folder / "rounds.jsonl"
        self.wire = Wire(folder / "wire")
        self.begun = self.wire.sent()  # tells this run's exchanges from an earlier one's of the same names
        self.cap, self.called = CAP, 0  # the turns of calls of this run
        self.strict = True  # the tool that takes a scope, until the provider refuses its schema
        self.system = made_up.system()

    def asked(
        self, line: dict[str, Any], messages: list[dict[str, Any]], tools: list[dict[str, Any]], **more: Any
    ) -> Any:
        """One request of the exchange that `line` names, retried where the gateway says so; the turn, or None for a
        refusal. Each attempt is a line of the log."""
        body = {
            "model": self.route,
            "messages": [{"role": "system", "content": self.system}, *messages],
            "tools": tools,
            "max_tokens": MOST,
        } | more
        for attempt in range(RETRIES + 1):
            before = self.wire.sent()
            if before >= self.cap:  # with tools the gateway sends one request for one, or none
                raise SystemExit(f"the cap of {self.cap} requests is spent")
            begun = time.perf_counter()
            response = self.client.post("/v1/chat/completions", headers=self.headers, json=body)
            said, sent = response.json(), self.wire.sent()
            kept: dict[str, Any] = line | {
                "run": self.begun,
                "wire": sent if sent > before else None,  # None: the gateway's own refusal
                "replays": sum(message["role"] == "assistant" for message in messages),
                "seconds": round(time.perf_counter() - begun, 2),
                "status": response.status_code,
            }
            if response.status_code == 200:
                [choice] = said["choices"]
                calls = choice["message"].get("tool_calls") or []
                kept |= {"model": said["model"], "finish": choice["finish_reason"], "calls": len(calls)} | said["usage"]
                kept |= {name: len(choice["message"].get(name) or "") for name in ("reasoning", "content")}
                self.called += bool(calls)
            else:
                kept |= {"error": said["error"]}
            with self.log.open("a", encoding="utf-8") as log:
                log.write(json.dumps(kept, ensure_ascii=False) + "\n")
            print(json.dumps({key: value for key, value in kept.items() if key != "error"}), flush=True)
            self.refused = response.status_code == 400
            if response.status_code == 200:
                if kept["wire"] == 1 and kept["prompt_tokens"] < LEAST:
                    raise SystemExit(f"the first request holds fewer than {LEAST} tokens")
                return choice
            if not said["error"]["retryable"] or attempt == RETRIES:
                return None
            time.sleep(PAUSE)

    def exchange(
        self,
        block: str,
        name: str,
        question: str,
        answer: Callable[[dict[str, Any]], tuple[str, bool]] = made_up.answer,
        last: int | None = None,
    ) -> str | None:
        """The model asked `question` and its calls answered until it answers in text, which is returned; None when it
        does not. From the request after round `last` on it may call no tool."""
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        for number in range(1, ROUNDS + 1):
            line = {"block": block, "exchange": name, "round": number}
            choice = {"tool_choice": "none"} if last is not None and number > last else {}
            turn = self.asked(line, messages, made_up.tools(self.strict), **choice)
            if turn is None and number == 1 and self.strict and self.refused:  # its schema, perhaps: once without
                self.strict = False
                turn = self.asked(line | {"lax": True}, messages, made_up.tools(False), **choice)
            if turn is None:
                return None
            message = turn["message"]
            if not message.get("tool_calls"):
                return message["content"] or None if turn["finish_reason"] == "stop" else None
            messages.append(message)
            for call in message["tool_calls"]:
                content, failed = answer(call)
                result = {"role": "tool", "tool_call_id": call["id"], "content": content}
                messages.append(result | ({"is_error": True} if failed else {}))
        return None

    def four(self, block: str, strict: int) -> None:
        """One request with a scope in four tools, as many as an agent's catalogue has, `strict` of them strict."""
        tools = [
            made_up.tool(name, f"The tool {name}.", {"scope": made_up.scope_schema()}, place < strict)
            for place, name in enumerate(("search", "find_entities", "facet", "read"))
        ]
        message, name = {"role": "user", "content": "Count the chunks of concept:2."}, f"{strict} of 4 strict"
        turn = self.asked({"block": block, "exchange": name, "round": 1}, [message], tools)
        self.noted(block, name, accepted=turn is not None)

    def noted(self, block: str, name: str, **fields: Any) -> None:
        with (self.folder / "ended.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps({"block": block, "exchange": name} | fields, ensure_ascii=False) + "\n")

    def e1(self) -> None:
        """Twenty exchanges of two rounds of tools or more: a list, then the texts it names."""
        for number, (question, title) in enumerate(made_up.largest(), 1):
            text = self.exchange("E1", str(number), question)
            self.noted("E1", str(number), text=text, right=concludes(text or "", title))

    def e2(self) -> None:
        """Two conversations of twelve rounds: a chain of documents, each naming the next."""
        for number in (0, 1):
            first = made_up.documents()[number * made_up.CHAIN].ref
            question = (
                f"Read {first} and follow its chain to the end, one document at a time. With which word does it end?"
            )
            text = self.exchange("E2", str(number + 1), question)
            self.noted("E2", str(number + 1), text=text, right=bool(text and made_up.WORDS[number] in text))

    def e3(self) -> None:
        """Twenty-four scopes, each written twice: under a strict tool and under one that is not; then the scope in
        four strict tools."""
        validator = Draft202012Validator(
            {"type": "object", "properties": {"scope": made_up.scope_schema()}, "required": ["scope"]}
        )
        for strict in (True, False):
            for number, (phrase, scope) in enumerate(made_up.scopes(), 1):
                name = f"{number} {'strict' if strict else 'lax'}"
                message = {"role": "user", "content": f"Count the chunks {phrase}."}
                turn = self.asked({"block": "E3", "exchange": name, "round": 1}, [message], made_up.tools(strict)[:1])
                called = ((turn or {}).get("message", {}).get("tool_calls") or [None])[0]
                try:
                    given: Any = json.loads(called["function"]["arguments"]) if called else None
                except ValueError:
                    given = None
                parses = given is not None and validator.is_valid(given)
                right = parses and made_up.chosen(given["scope"]) == made_up.chosen(scope)
                self.noted(
                    "E3", name, strict=strict, called=called is not None, parses=parses, right=right, given=given
                )
        self.four("E3", 4)

    def e4(self) -> None:
        """Ten exchanges off the straight way: a tool that fails once, several calls asked for at once, and no more
        tools after the first round."""
        for number, document in enumerate(made_up.documents()[4:8], 1):
            failed: list[str] = []

            def once(call: dict[str, Any], failed: list[str] = failed) -> tuple[str, bool]:
                if failed:
                    return made_up.answer(call)
                failed.append(call["id"])
                return "The store did not answer in time. Call again.", True

            text = self.exchange("E4", f"error {number}", f"Which value does {document.ref} state?", once)
            self.noted("E4", f"error {number}", text=text, right=bool(text and str(document.value) in text))
        for number in range(3):
            three = made_up.documents()[number * 3 : number * 3 + 3]
            named = ", ".join(document.ref for document in three)
            text = self.exchange(
                "E4", f"several {number + 1}", f"Which values do these state: {named}? Read the three at once."
            )
            right = bool(text and all(str(document.value) in text for document in three))
            self.noted("E4", f"several {number + 1}", text=text, right=right)
        for number in range(3):
            named = " and ".join(document.ref for document in made_up.documents()[number * 2 + 9 : number * 2 + 11])
            question = f"Which values do {named} state? Read them one after the other, not at once."
            text = self.exchange("E4", f"none {number + 1}", question, last=1)
            self.noted("E4", f"none {number + 1}", text=text, right=text is not None)

    def e5(self) -> None:
        """Ten first rounds, each ended without tools in three ways: at once; told that no tool can be called and asked
        for the answer; and so asked on a new history that holds what the round had read. Then the scope in four tools
        that are not strict, and in four of which two are."""
        documents, ask = made_up.documents(), "No tool can be called any more. Answer now from what you have read, and"
        ask += " say what is missing."
        for number, document in enumerate(documents[:10], 1):
            question = f"Which values do {document.ref} and {documents[number + 12].ref} state? Read them one after the"
            user = {"role": "user", "content": f"{question} other, not at once."}
            turn = self.asked({"block": "E5", "exchange": str(number), "round": 1}, [user], made_up.tools(self.strict))
            calls = turn["message"].get("tool_calls") or [] if turn else []
            if not turn or len(calls) != 1:
                continue  # no round of one tool to end
            content, _ = made_up.answer(calls[0])
            history = [user, turn["message"], {"role": "tool", "tool_call_id": calls[0]["id"], "content": content}]
            notes = f"{user['content']}\n\nRead so far, {document.ref}:\n{content}\n\n{ask}"
            for arm, messages in (
                ("bare", history),
                ("told", [*history, {"role": "user", "content": ask}]),
                ("fresh", [{"role": "user", "content": notes}]),
            ):
                line = {"block": "E5", "exchange": str(number), "round": 2, "arm": arm}
                last = self.asked(line, messages, made_up.tools(self.strict), tool_choice="none")
                text = last["message"]["content"] if last else ""
                stated = set(re.findall(r"(?<![\w-])\d{4}(?![\w-])", text))
                ended = bool(text) and last["finish_reason"] == "stop"
                self.noted("E5", str(number), arm=arm, ended=ended, right=stated == {str(document.value)}, said=text)
        self.four("E5", 0)
        self.four("E5", 2)

    def e6(self) -> None:
        """Exchanges of E1 under a system text that asks for a sentence before a set of calls, until ten turns of calls
        were read."""
        self.system += INTENT
        self.cap = min(CAP, self.begun + PROBE)
        for number, (question, title) in enumerate(made_up.largest(), 1):
            text = self.exchange("E6", str(number), question)
            self.noted("E6", str(number), text=text, right=concludes(text or "", title))
            if self.called >= CALLED:
                return


def judged(folder: Path) -> bool:
    """The rules over what the folder holds, printed with what is only reported; whether every rule holds."""

    def held(name: str) -> list[dict[str, Any]]:
        path = folder / name
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    lines, ended = held("rounds.jsonl"), held("ended.jsonl")
    wires = {int(path.stem): json.loads(path.read_text(encoding="utf-8")) for path in (folder / "wire").glob("*.json")}
    exchanges: defaultdict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for line in lines:
        exchanges[line["block"], line["exchange"], line.get("run", 0)].append(line)
    loops = {key: those for key, those in exchanges.items() if key[0] != "E3"}
    replays = [line for those in loops.values() for line in those if line["replays"]]
    refused = [line for line in replays if line["status"] == 400]
    ends = [bool(one["text"]) for one in ended if one["block"] in LOOPS]
    asked = [one["ended"] for one in ended if one.get("arm") in ("told", "fresh")]

    unlike, thought, compared = 0, 0, 0  # turns sent back, against what the provider had answered in their exchange
    for those in loops.values():
        answers = [blocks(wires[line["wire"]]["events"]) for line in those if line["status"] == 200]
        for line in those:
            if line["wire"] is None:
                continue
            sent = [m["content"] for m in wires[line["wire"]]["request"]["messages"] if m["role"] == "assistant"]
            compared += len(sent)
            unlike += sum(back != came for back, came in zip(sent, answers, strict=False))
            thought += sum(any(block["type"] == "thinking" for block in back) for back in sent)
    later = [line for (block, *_), those in loops.items() if block in CACHED for line in those]
    later = [line for line in later if line["round"] > 1 and line["status"] == 200]
    uncached = [line for line in later if not line.get("cached_prompt_tokens")]
    rules = {  # how many hold, of how many
        "every request that replays a turn is accepted": (len(replays) - len(refused), len(replays)),
        f"every exchange of {', '.join(LOOPS)} ends in a text": (sum(ends), len(ends)),
        "every turn goes back as it came": (compared - unlike, compared),
        "a thinking block goes back in one of them at least": (min(thought, 1), min(compared, 1)),
        f"every later request of {', '.join(CACHED)} reads the cache": (len(later) - len(uncached), len(later)),
        f"{CAP} requests at most": (min(len(wires), CAP), len(wires)),
        "every answer asked for without tools is a whole text": (sum(asked), len(asked)),
    }
    for rule, (good, of) in rules.items():
        print(("holds " if good == of else "FAILS ") if of else "unread", f"{rule} ({good} of {of})")
    print("turns sent back with thinking", thought)

    print(
        "statuses",
        dict(Counter(line["status"] for line in lines)),
        "models",
        sorted({line["model"] for line in lines if "model" in line}),
    )
    for block in LOOPS:
        right = [one["right"] for one in ended if one["block"] == block]
        seconds = [
            line["seconds"]
            for key, those in loops.items()
            if key[0] == block
            for line in those
            if line["status"] == 200
        ]
        if seconds:
            print(
                f"{block}: right {sum(right)} of {len(right)}; seconds a request:"
                f" median {statistics.median(seconds)}, most {max(seconds)}"
            )
    print("turns with several calls", sum(line.get("calls", 0) > 1 for line in lines))
    shares = []
    for key, those in loops.items():
        for before, line in zip(those, those[1:], strict=False):
            if key[0] in CACHED and before["status"] == line["status"] == 200:
                shares.append(line["cached_prompt_tokens"] / before["prompt_tokens"])
    if shares:
        print(
            f"cached tokens against the prompt before: median {statistics.median(shares):.3f}, least {min(shares):.3f}"
        )
    for strict in (True, False):
        those = [one for one in ended if one.get("strict") is strict]
        print(
            f"E3 {'strict' if strict else 'lax'}:",
            {key: sum(one[key] for one in those) for key in ("called", "parses", "right")},
            "of",
            len(those),
        )
        print("  not right:", [one["exchange"] for one in those if not one["right"]])
    for arm in ("bare", "told", "fresh"):
        those = [one for one in ended if one.get("arm") == arm]
        tokens = [line["completion_tokens"] for line in lines if line.get("arm") == arm and line["status"] == 200]
        ended_right = {key: sum(one.get(key, False) for one in those) for key in ("ended", "right")}
        print(f"E5 {arm}:", ended_right, "of", len(those), "tokens of an answer", sorted(tokens))
    called = [line for line in lines if line["block"] == "E6" and line.get("calls")]
    kinds = [{block["type"] for block in blocks(wires[line["wire"]]["events"])} for line in called]
    print(
        f"E6: of {len(called)} turns of calls {sum('thinking' in types for types in kinds)} hold thinking,",
        f"{sum(line['reasoning'] > 0 for line in called)} show it,",
        f"{sum(line['content'] > 0 for line in called)} say what they look for,",
        f"{sum(line['reasoning'] + line['content'] > 0 for line in called)} do either",
    )
    print("a scope in four tools accepted:", {one["exchange"]: one["accepted"] for one in ended if "accepted" in one})
    for number, wire in sorted(wires.items()):
        if wire.get("status") not in (None, 200):
            print("refused", number, wire["status"], wire.get("body", "")[:400])
    return all(good == of for good, of in rules.values())


def main() -> int:
    routes, route, folder, *names = sys.argv[1:]
    out = Path(folder)
    if names == ["judge"]:
        return 0 if judged(out) else 1
    config = api.load(Path(routes), os.environ)
    served = config.backends[config.routes[route].backend].type
    if served != "anthropic":  # the record, the cap and the judge are of that provider's client and its events
        raise SystemExit(f"route {route} is served by an {served} backend, whose requests are not recorded")
    if "E6" in names and len(names) > 1:  # its cap, its count of turns and its system text are the whole run's
        raise SystemExit("E6 is run alone")
    (out / "wire").mkdir(parents=True, exist_ok=True)
    wire = Wire(out / "wire")

    def recorded(base_url: str, key: str) -> anthropic.AsyncAnthropic:
        carried = anthropic.DefaultAsyncHttpxClient(transport=wire)
        return anthropic.AsyncAnthropic(api_key=key, base_url=base_url, max_retries=0, http_client=carried)

    chat.client = recorded
    with TestClient(api.create(config, os.environ, 4_000_000)) as client:
        run = Run(client, route, os.environ[config.callers["agent"]], out)
        for name in names or ("E1", "E2", "E3", "E4", "E5"):
            {"E1": run.e1, "E2": run.e2, "E3": run.e3, "E4": run.e4, "E5": run.e5, "E6": run.e6}[name]()
    return 0 if judged(out) else 1


if __name__ == "__main__":
    raise SystemExit(main())
